"""원본 보존형 CSV 처리와 구간별 최대 생산량 기준 선택."""
from __future__ import annotations

import csv
import hashlib
import math
import unicodedata
from pathlib import Path
from dataclasses import dataclass

import numpy as np
import pandas as pd

SOURCE_URL = "https://adp.rda.go.kr/portal/pub/idc/tomatoModel.do"
DATA_URL = "https://adp.rda.go.kr/portal/pub/idc/tomatoData.do"
PAPER_URL = "https://doi.org/10.22716/sckt.2024.12.3.002"
STAGES = ["생육초기", "생육중기(9~10월)", "생육중기(11~12월)",
          "생육중기(1~2월)", "생육중기(3~6월)", "생육말기(7~8월)"]
STAGE_IDS = ["early", "mid_09_10", "mid_11_12", "mid_01_02", "mid_03_06", "late_07_08"]
# 원 단위는 별도 보존. 특히 급액량 단위를 이름에서 추정하지 않는다.
SPECS = [
    ("누적일사량", "solar_radiation", "J/cm²/day", "range"),
    ("외기기온", "outside_temperature", "°C", "range"),
    ("생산량", "yield", "kg/3.3m²", "집계 기간 미확인"),
    ("생장길이", "growth_length", "cm", "개요: 1주 생장점 증가 길이; 기준표 집계 기간 미확인"),
    ("줄기굵기", "stem_diameter", "mm", "개요: 개화화방 아래 약 2cm; 기준표 집계 미확인"),
    ("화방높이", "inflorescence_height", "cm", "개요: 개화화방~생장점; 기준표 집계 미확인"),
    ("일일 평균온도", "daily_temperature", "°C", "평균의 관측 기간·시간 경계 미확인"),
    ("주간 평균온도", "day_temperature", "°C", "낮 시간대 정의 및 집계 기간 미확인"),
    ("야간 평균온도", "night_temperature", "°C", "밤 시간대 정의 및 집계 기간 미확인"),
    ("새벽 온도", "dawn_temperature", "°C", "새벽 시간대·집계 기간 미확인"),
    ("주간 평균습도", "day_humidity", "%", "낮 시간대 정의 및 집계 기간 미확인"),
    ("잔존CO₂", "co2", "ppm", "잔존 의미·측정 시각·집계 기간 미확인"),
    ("급액횟수", "irrigation_count", "회", "횟수 집계 기간 미확인"),
    ("급액 EC", "irrigation_ec", "dS/m", "측정 위치·집계 기간 미확인"),
    ("급액 pH", "irrigation_ph", "무차원", "원 단위 공란; 측정 위치·집계 기간 미확인"),
    ("1회 급액량", "irrigation_per_event", "cc/day (원문)", "명칭과 단위 불일치: cc/회로 변경 금지; 주당·면적당 기준 미확인"),
    ("1일 급액량", "irrigation_daily", "cc/day (원문)", "주당·면적당 기준 및 집계 기간 미확인"),
]
METRICS = [s[1] for s in SPECS[2:]]
LABELS = {s[1]: s[0] for s in SPECS}
UNITS = {s[1]: s[2] for s in SPECS}
BOUNDS = ["solar_radiation_lower", "solar_radiation_upper",
          "outside_temperature_lower", "outside_temperature_upper"]
GROUP = ["facility_type", "stage_id", *BOUNDS]


def parse_number(value):
    """결측 표기만 NaN으로; 잘못된 숫자, 무한대는 오류로 노출."""
    if value is None or value is pd.NA or (isinstance(value, (float, np.floating)) and np.isnan(value)) or (isinstance(value, str) and value.strip() in {"", "-"}):
        return float("nan")
    if isinstance(value, (bool, np.bool_)):
        raise ValueError("불리언은 측정값이 아닙니다")
    if not isinstance(value, (str, int, float, np.number)):
        raise ValueError(f"숫자 자료형 오류: {type(value).__name__}")
    number = float(value.replace(",", "").strip() if isinstance(value, str) else value)
    if not math.isfinite(number):
        raise ValueError("유한한 숫자가 필요합니다")
    return number


def parse_interval(text):
    parts = text.split("~")
    if len(parts) != 2:
        raise ValueError(f"구간 표기 오류: {text}")
    low, high = map(parse_number, parts)
    if not math.isfinite(low) or not math.isfinite(high) or low > high:
        raise ValueError(f"구간 상하한 오류: {text}")
    return low, high


def preprocess(data_dir):
    """CSV 6개를 엄격하게 읽고 원문/행 번호/해시를 보존한다. 파일 쓰기 없음."""
    data_dir = Path(data_dir)
    paths = sorted(p for p in data_dir.iterdir()
                   if p.is_file() and p.suffix.lower() == ".csv"
                   and unicodedata.normalize("NFC", p.name).startswith("완숙토마토-")
                   and unicodedata.normalize("NFC", p.stem).endswith("_생산성향상모델"))
    if len(paths) != 6:
        raise ValueError(f"원본 CSV 6개가 필요합니다. 발견: {len(paths)}")
    records, manifest, dictionary = [], [], []
    seen_stages = set()
    expected_headers = [s[0] for s in SPECS]
    expected_units = None
    for path in paths:
        blob = path.read_bytes()
        rows = list(csv.reader(blob.decode("utf-8-sig").splitlines()))
        if len(rows) < 3 or rows[0] != expected_headers or any(len(r) != 17 for r in rows):
            raise ValueError(f"헤더/행 구조 불일치: {path.name}")
        if expected_units is None:
            expected_units = rows[1]
        if rows[1] != expected_units:
            raise ValueError(f"단위 행 불일치: {path.name}")
        # 판별용 문자열만 정규화한다. 파일 읽기·출처 기록에는 실제 Path/name을 사용한다.
        normalized_stem = unicodedata.normalize("NFC", path.stem)
        stage = normalized_stem.removeprefix("완숙토마토-").removesuffix("_생산성향상모델")
        if stage not in STAGES or stage in seen_stages:
            raise ValueError(f"생육 시기 불일치/중복: {stage}")
        seen_stages.add(stage)
        sid = STAGE_IDS[STAGES.index(stage)]
        digest = hashlib.sha256(blob).hexdigest()
        manifest.append(dict(source_file=path.name, sha256=digest, bytes=len(blob),
                             encoding="utf-8-sig", rows=len(rows)-2,
                             source_url=SOURCE_URL, facility_type="plastic",
                             facility_evidence="사용자 확인: 완숙토마토 비닐 온실", collection_date=None))
        for line, values in enumerate(rows[2:], 3):
            record = dict(reference_id=f"{sid}_{line:03d}", source_file=path.name,
                          source_row=line, source_sha256=digest, stage=stage, stage_id=sid,
                          stage_order=STAGES.index(stage), facility_type="plastic",
                          facility_label="비닐 온실", crop="완숙토마토", source_url=SOURCE_URL)
            for value, (_, key, _, _) in zip(values, SPECS):
                record[f"raw_{key}"] = value
                if key in {"solar_radiation", "outside_temperature"}:
                    record[f"{key}_lower"], record[f"{key}_upper"] = parse_interval(value)
                else:
                    record[key] = parse_number(value)
            records.append(record)
    if seen_stages != set(STAGES):
        raise ValueError("생육 시기 누락")
    frame = pd.DataFrame(records).sort_values(["stage_order", "source_row"]).reset_index(drop=True)
    for (original, key, unit, note), raw_unit in zip(SPECS, expected_units):
        keys = [f"{key}_lower", f"{key}_upper"] if key in {"solar_radiation", "outside_temperature"} else [key]
        for field in keys:
            dictionary.append(dict(variable=field, original_name=original, original_unit=raw_unit,
                                   display_unit=unit, dtype=str(frame[field].dtype),
                                   role="구간 검색" if len(keys) == 2 else "비교 기준",
                                   missing_policy="NaN 보존; 보간/0 대체/임의 보정 없음", note=note))
        dictionary.append(dict(variable=f"raw_{key}", original_name=original,
                               original_unit=raw_unit, display_unit=raw_unit, dtype="string",
                               role="원문 추적", missing_policy="원문 유지", note="쉼표·범위·결측 표기 그대로 보존"))
    metadata_notes = {
        "reference_id": "생육 시기 ID + 원본 행 번호; 농가 식별자 아님",
        "source_file": "원본 파일명", "source_row": "헤더·단위 행을 포함한 1부터 시작하는 CSV 행 번호",
        "source_sha256": "원본 바이트 SHA-256", "stage": "원본 파일명에서 읽은 시기; 초기 월은 추정하지 않음",
        "stage_id": "시기별 영문 ID", "stage_order": "작기 순서; 연속 시간 관측값 아님",
        "facility_type": "plastic; 사용자 확인 근거", "facility_label": "비닐 온실",
        "crop": "완숙토마토", "source_url": "원출처 URL"}
    for key, note in metadata_notes.items():
        dictionary.append(dict(variable=key, original_name="", original_unit="", display_unit="",
                               dtype=str(frame[key].dtype), role="메타데이터", missing_policy="필수", note=note))
    return frame, pd.DataFrame(manifest), pd.DataFrame(dictionary)


def load_processed(path_or_buffer):
    """원문 숫자 문자열이 자동 변환되지 않도록 처리 CSV를 재읽는다."""
    frame = pd.read_csv(path_or_buffer, keep_default_na=False,
                        dtype={f"raw_{key}": str for _, key, _, _ in SPECS})
    for key in METRICS:
        frame[key] = pd.to_numeric(frame[key].replace("", np.nan), errors="raise").astype(float)
    return frame


def validate_roundtrip(frame, data_dir):
    """모든 원문 셀, 숫자/구간 및 해시를 다시 대조. 삭제·중복·행 이동 검출."""
    if not frame.reference_id.is_unique:
        raise AssertionError("reference_id 중복")
    checked = 0
    for filename, part in frame.groupby("source_file", sort=False):
        blob = (Path(data_dir) / filename).read_bytes()
        rows = list(csv.reader(blob.decode("utf-8-sig").splitlines()))
        assert len(part) == len(rows)-2
        assert sorted(part.source_row.tolist()) == list(range(3, len(rows)+1))
        assert part.source_sha256.eq(hashlib.sha256(blob).hexdigest()).all()
        for _, row in part.iterrows():
            for value, (_, key, _, _) in zip(rows[int(row.source_row)-1], SPECS):
                assert row[f"raw_{key}"] == value
                if key in {"solar_radiation", "outside_temperature"}:
                    assert (row[f"{key}_lower"], row[f"{key}_upper"]) == parse_interval(value)
                else:
                    expected = parse_number(value)
                    assert (pd.isna(expected) and pd.isna(row[key])) or expected == row[key]
                checked += 1
    return {"rows": len(frame), "original_cells_checked": checked, "result": "passed"}


def interval_maxima(frame):
    """동일한 외부 환경 구간별 최대 생산량 동률 후보를 모두 반환."""
    best = frame.groupby(GROUP, dropna=False)["yield"].transform("max")
    return frame.loc[frame["yield"].notna() & frame["yield"].eq(best)].copy()


def quality_report(frame):
    """기계적 검토 플래그. 오류로 단정하거나 자동 삭제하지 않는다."""
    findings = []
    def add(mask, variable, rule, detail):
        for _, row in frame.loc[mask].iterrows():
            findings.append(dict(reference_id=row.reference_id, source_file=row.source_file,
                                 source_row=int(row.source_row), variable=variable, rule=rule,
                                 detail=detail, action="원값 보존; 원자료/집계 방식 확인"))
    for key in METRICS:
        series = frame[key]
        if key == "day_humidity":
            add((series < 0) | (series > 100), key, "physical_bounds", "습도 0~100% 밖")
        elif key == "irrigation_ph":
            add((series < 0) | (series > 14), key, "physical_bounds", "pH 0~14 밖")
        elif "temperature" not in key:
            add(series < 0, key, "physical_bounds", "음수 값")
        for sid in STAGE_IDS:
            mask = frame.stage_id.eq(sid)
            group = series[mask].dropna()
            if len(group) < 4:
                continue
            q1, q3 = group.quantile([.25, .75]); iqr = q3-q1
            if iqr > 0:
                add(mask & ((series < q1-1.5*iqr) | (series > q3+1.5*iqr)),
                    key, "stage_iqr_screen", "시기별 1.5 IQR 밖; 통계적 검토 후보이며 오류 아님")
    lo = frame[["day_temperature", "night_temperature"]].min(axis=1)
    hi = frame[["day_temperature", "night_temperature"]].max(axis=1)
    add((frame.daily_temperature < lo) | (frame.daily_temperature > hi),
        "daily_temperature", "temperature_consistency", "동일 집계라면 일평균은 주야간 평균 사이여야 함")
    product = frame.irrigation_count * frame.irrigation_per_event
    available = product.notna() & frame.irrigation_daily.notna()
    add(available & ~np.isclose(product, frame.irrigation_daily, rtol=0, atol=1e-9),
        "irrigation_daily", "irrigation_product_review", "횟수×1회량과 1일량 불일치; 평균의 곱과 곱의 평균은 다를 수 있음")
    payload = [*GROUP, *METRICS]
    add(frame.duplicated(payload, keep=False), "all", "duplicate_payload", "메타데이터 제외 완전 중복")
    return pd.DataFrame(findings, columns=["reference_id", "source_file", "source_row", "variable", "rule", "detail", "action"])


@dataclass
class Selection:
    status: str
    message: str
    matched: pd.DataFrame
    candidates: pd.DataFrame
    interval_count: int = 0

    @property
    def selected_id(self):
        return self.candidates.iloc[0].reference_id if self.status == "selected" else None


def select_reference(frame, stage, solar_radiation, outside_temperature, facility_type="plastic"):
    """양끝 포함. 경계 중복 시 각 구간의 최대 후보 모두 보존하고 자동 단일화하지 않음."""
    empty = frame.iloc[:0].copy()
    def fail(status, message):
        return Selection(status, message, empty.copy(), empty.copy())
    if not isinstance(stage, str):
        return fail("invalid_stage", "문자열 생육 시기 또는 stage_id가 필요합니다")
    stage = unicodedata.normalize("NFC", stage)
    if stage in STAGES:
        sid = STAGE_IDS[STAGES.index(stage)]
    elif stage in STAGE_IDS:
        sid = stage
    else:
        return fail("invalid_stage", "정의된 생육 시기 또는 stage_id가 필요합니다")
    if facility_type != "plastic":
        return fail("unsupported_facility", "현재 데이터는 비닐 온실만 지원합니다")
    try:
        solar, outside = parse_number(solar_radiation), parse_number(outside_temperature)
    except (ValueError, TypeError):
        return fail("invalid_input", "구간 검색에는 유한한 단일 숫자가 필요합니다")
    if not math.isfinite(solar) or not math.isfinite(outside):
        return fail("missing_input", "누적일사량 또는 외기기온이 누락되었습니다")
    if solar < 0:
        return fail("invalid_input", "누적일사량은 음수일 수 없습니다")
    mask = (frame.stage_id.eq(sid) & frame.facility_type.eq(facility_type)
            & frame.solar_radiation_lower.le(solar) & frame.solar_radiation_upper.ge(solar)
            & frame.outside_temperature_lower.le(outside) & frame.outside_temperature_upper.ge(outside))
    matched = frame.loc[mask].copy()
    if matched.empty:
        return fail("no_match", "두 조건을 모두 포함하는 기준 없음; 최근접/외삽 적용 안 함")
    count = len(matched[GROUP].drop_duplicates())
    candidates = interval_maxima(matched).sort_values([*BOUNDS, "reference_id"]).reset_index(drop=True)
    if len(interval_maxima(matched)[GROUP].drop_duplicates()) != count:
        return Selection("missing_reference_yield", "일부 구간의 생산량 기준 결측; 자동 선정 불가", matched, candidates, count)
    if count > 1:
        return Selection("ambiguous_boundary", "경계 중복: 구간별 최대 생산량 후보 모두 보존; 사용자/분석자 확인 필요", matched, candidates, count)
    if len(candidates) > 1:
        return Selection("ambiguous_tie", "동일 구간 최대 생산량 동률: 모든 후보 보존", matched, candidates, count)
    return Selection("selected", "동일 구간 최대 생산량 기준 1개 선정; 절대 최적값/예측값 아님", matched, candidates, count)


def stage_scales(frame, stage_id):
    """시기별 기준표 IQR. 농가 모집단 표준편차나 허용오차가 아님."""
    part = frame.loc[frame.stage_id.eq(stage_id), METRICS]
    return part.quantile(.75)-part.quantile(.25)


def compare_farm(frame, selection, current, *, units=None, confirmed_variables=()):
    """후보별 비교. 원 단위/기간/측정 기준 확인을 명시한 변수만 편차 계산.

    current는 공통 변수명->수치. units는 UNITS와 일치하는 명시적 단위.
    confirmed_variables는 사용자가 단위 외 집계기간·측정 정의도 확인한 항목.
    미확인 값도 원값/기준값은 보존하나 비교 불가 상태로 반환한다.
    """
    unknown = set(current)-set(METRICS)
    if unknown:
        raise ValueError(f"알 수 없는 비교 변수: {sorted(unknown)}")
    units = units or {}
    confirmed = set(confirmed_variables)
    if not confirmed.issubset(METRICS):
        raise ValueError("confirmed_variables에 알 수 없는 변수가 있습니다")
    columns = ["reference_id", "selection_status", "variable", "label", "unit", "current",
               "reference", "difference", "stage_iqr", "scaled_difference", "status", "reference_review_rules"]
    flags = quality_report(frame)
    output = []
    for _, ref in selection.candidates.iterrows():
        scales = stage_scales(frame, ref.stage_id)
        for key in METRICS:
            value, status = np.nan, "comparable"
            try:
                value = parse_number(current.get(key))
            except (TypeError, ValueError):
                status = "invalid_current"
            reference = ref[key]
            if status == "invalid_current":
                pass
            elif pd.isna(value):
                status = "missing_current"
            elif pd.isna(reference):
                status = "missing_reference"
            elif (key == "day_humidity" and not 0 <= value <= 100) or (key == "irrigation_ph" and not 0 <= value <= 14) or ("temperature" not in key and value < 0):
                status = "invalid_current"
            elif units.get(key) != UNITS[key]:
                status = "unit_unconfirmed_or_mismatch"
            elif key not in confirmed:
                status = "metadata_unconfirmed"
            diff = value-reference if status == "comparable" else np.nan
            scale = scales[key]
            scaled = diff/scale if status == "comparable" and pd.notna(scale) and scale > 0 else np.nan
            if status == "comparable" and (pd.isna(scale) or scale <= 0):
                status = "comparable_no_scale"
            output.append([ref.reference_id, selection.status, key, LABELS[key], UNITS[key],
                           value, reference, diff, scale, scaled, status,
                           ";".join(sorted(set(flags.loc[flags.reference_id.eq(ref.reference_id)
                               & flags.variable.isin([key, "all"]), "rule"])))])
    result = pd.DataFrame(output, columns=columns)
    result.attrs.update(selection_status=selection.status, message=selection.message,
                        note="정규화 차이=(현재-기준)/동일 시기 기준표 IQR; 적정 범위·위험 점수 아님")
    return result
