"""웹 입력 계약과 화면 어댑터. 분석 계산은 benchmark/plots 함수를 재사용한다."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from io import StringIO
import math
import unicodedata

import pandas as pd

from .benchmark import (STAGES, STAGE_IDS, SPECS, METRICS, LABELS, UNITS,
                        Selection, parse_number, select_reference, compare_farm)

INPUT_KINDS = ["테스트 입력(실제 농가 아님)", "사용자 제공 농가 자료(현장 검증 전)"]
STATUS_LABELS = {
    "comparable": "비교 가능", "comparable_no_scale": "원 단위 비교 가능 · IQR 없음",
    "missing_current": "현재값 미입력", "missing_reference": "기준값 결측",
    "invalid_current": "현재값 오류", "unit_unconfirmed_or_mismatch": "단위 미확인 또는 불일치",
    "metadata_unconfirmed": "집계 기간·측정 정의 미확인",
}
SELECTION_LABELS = {
    "selected": "기준 선정 완료", "ambiguous_boundary": "구간 경계 중복 · 후보 선택 필요",
    "ambiguous_tie": "최대 생산량 동률 · 후보 선택 필요", "no_match": "해당 조건의 비교 기준 없음",
    "invalid_stage": "생육 시기 오류", "invalid_input": "검색값 오류", "missing_input": "검색값 누락",
    "missing_reference_yield": "생산량 기준 결측", "unsupported_facility": "지원하지 않는 시설",
}


@dataclass(frozen=True)
class FarmInput:
    stage_id: str
    solar_radiation: float
    outside_temperature: float
    values: dict[str, float] = field(default_factory=dict)
    input_kind: str = INPUT_KINDS[0]
    label: str = "현재 입력"


def normalize_stage(stage):
    """직접/CSV/단계 입력이 공유하는 생육 시기 검증."""
    if not isinstance(stage, str):
        raise ValueError("생육 시기를 선택해 주세요.")
    stage = unicodedata.normalize("NFC", stage.strip())
    sid = STAGE_IDS[STAGES.index(stage)] if stage in STAGES else stage
    if sid not in STAGE_IDS:
        raise ValueError("정의된 생육 시기를 선택해 주세요.")
    return sid


def validate_numbers(values, *, required=()):
    """단계 입력과 최종 입력에 동일한 수치·결측 검증 적용."""
    numbers = {}
    for key in required:
        if key not in values:
            raise ValueError(f"{LABELS[key]}은 필수 입력입니다.")
    for key, value in values.items():
        if key not in ["solar_radiation", "outside_temperature", *METRICS]:
            raise ValueError(f"알 수 없는 변수: {key}")
        try:
            number = parse_number(value)
        except (ValueError, TypeError, OverflowError):
            raise ValueError(f"{LABELS[key]}: 유한한 숫자를 입력해 주세요.") from None
        if math.isnan(number):
            if key in required:
                raise ValueError(f"{LABELS[key]}은 필수 입력입니다.")
            continue
        if key == "day_humidity" and not 0 <= number <= 100:
            raise ValueError("주간 평균습도는 0~100% 사이여야 합니다.")
        if key == "irrigation_ph" and not 0 <= number <= 14:
            raise ValueError("급액 pH는 0~14 사이인지 확인해 주세요.")
        if "temperature" not in key and number < 0:
            raise ValueError(f"{LABELS[key]}은 음수일 수 없습니다.")
        numbers[key] = number
    return numbers


def validate_input(stage, solar, outside, values, *, input_kind=INPUT_KINDS[0], label="현재 입력"):
    """숫자 오류·필수 누락은 명시적으로 거부; 선택 항목의 결측은 비워 둔다."""
    sid = normalize_stage(stage)
    if input_kind not in INPUT_KINDS:
        raise ValueError("자료 구분을 선택해 주세요.")
    unknown = set(values)-set(METRICS)
    if unknown:
        raise ValueError(f"알 수 없는 비교 변수: {', '.join(sorted(unknown))}")
    numbers = validate_numbers({"solar_radiation":solar,"outside_temperature":outside,**values},
                               required=('solar_radiation','outside_temperature'))
    return FarmInput(sid, numbers.pop("solar_radiation"), numbers.pop("outside_temperature"),
                     numbers, input_kind, str(label).strip()[:100] or "현재 입력")


def read_farm_csv(content: bytes, *, input_kind=INPUT_KINDS[0]):
    """UTF-8/BOM 또는 CP949, 1~1000행. 잘못된 행을 조용히 삭제하지 않는다."""
    if len(content) > 5 * 1024 * 1024:
        raise ValueError("CSV는 5MB 이하로 업로드해 주세요.")
    text = None
    for encoding in ["utf-8-sig", "cp949"]:
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("UTF-8 또는 CP949 인코딩 CSV가 필요합니다.")
    try:
        rows = [row for row in csv.reader(StringIO(text), strict=True) if any(c.strip() for c in row)]
    except csv.Error:
        raise ValueError("CSV 구분자와 따옴표 형식을 확인해 주세요.") from None
    if len(rows) < 2:
        raise ValueError("헤더와 최소 1개 데이터 행이 필요합니다. 양식에는 임의 데이터가 없습니다.")
    if len(rows) > 1001:
        raise ValueError("한 번에 최대 1,000개 데이터 행을 읽을 수 있습니다.")
    aliases = {original: key for original, key, _, _ in SPECS}
    aliases.update({"생육 시기": "stage_id", "생육시기": "stage_id", "stage": "stage_id", "농가명": "label"})
    headers = []
    for raw in rows[0]:
        name = unicodedata.normalize("NFC", raw.strip())
        headers.append(aliases.get(name, name))
    allowed = {"stage_id", "solar_radiation", "outside_temperature", "label", *METRICS}
    unknown = set(headers)-allowed
    if unknown:
        raise ValueError(f"지원하지 않는 열: {', '.join(sorted(unknown))}. 입력 양식을 확인해 주세요.")
    if len(headers) != len(set(headers)):
        raise ValueError("정규화 후 중복되는 열 이름이 있습니다.")
    missing = {"stage_id", "solar_radiation", "outside_temperature"}-set(headers)
    if missing:
        raise ValueError(f"필수 열 누락: {', '.join(sorted(missing))}")
    records = []
    for line, row in enumerate(rows[1:], 2):
        if len(row) != len(headers):
            raise ValueError(f"{line}행: 헤더와 열 개수가 다릅니다.")
        payload = dict(zip(headers, row))
        try:
            record = validate_input(payload["stage_id"], payload["solar_radiation"], payload["outside_temperature"],
                                    {key: payload[key] for key in METRICS if key in payload},
                                    input_kind=input_kind, label=payload.get("label") or f"CSV {line}행")
        except ValueError as exc:
            raise ValueError(f"{line}행: {exc}") from None
        records.append(record)
    return records


def csv_template():
    output = StringIO()
    csv.writer(output).writerow(["label", "stage_id", "solar_radiation", "outside_temperature", *METRICS])
    return output.getvalue().encode("utf-8-sig")


def analyse_input(frame, record, *, candidate_id=None, confirmed_variables=(), units_confirmed=True):
    """현재 자료를 기존 노트북과 동일한 함수에 전달. 후보 선택은 계산식과 분리."""
    selection = select_reference(frame, record.stage_id, record.solar_radiation, record.outside_temperature)
    chosen = None
    if candidate_id is not None:
        if candidate_id not in set(selection.candidates.reference_id):
            raise ValueError("현재 검색 결과에 없는 기준 후보입니다.")
        chosen = candidate_id
    elif selection.status == "selected":
        chosen = selection.selected_id
    candidates = (selection.candidates.loc[selection.candidates.reference_id.eq(chosen)].copy()
                  if chosen is not None else selection.candidates.iloc[:0].copy())
    # 원래 모호성 상태와 전체 후보는 selection에 보존한다.
    comparison_selection = Selection(selection.status, selection.message, selection.matched, candidates, selection.interval_count)
    comparison = compare_farm(frame, comparison_selection, record.values,
                              units=UNITS if units_confirmed else {}, confirmed_variables=confirmed_variables)
    return selection, chosen, comparison


def display_comparison(comparison):
    columns = ["항목", "현재값", "기준값", "단위", "차이(현재-기준)", "정규화 편차", "비교 상태", "기준값 검토 사항"]
    if comparison.empty:
        return pd.DataFrame(columns=columns)
    result = comparison[["label", "current", "reference", "unit", "difference", "scaled_difference", "status", "reference_review_rules"]].copy()
    result["status"] = result.status.map(STATUS_LABELS)
    result["reference_review_rules"] = result.reference_review_rules.map(lambda s: " · ".join({
        "stage_iqr_screen": "기준표 분포 검토", "temperature_consistency": "주야간 평균 정합성 검토",
        "irrigation_product_review": "급액 집계 방식 검토", "duplicate_payload": "중복 검토",
        "physical_bounds": "물리 범위 검토"}.get(k, k) for k in s.split(";") if k))
    result.columns = columns
    return result


def comparison_chart_data(comparison):
    """정규화된 기존 계산값만 추출하며 새 수치/누락값 0을 생성하지 않는다."""
    result = comparison.loc[comparison.scaled_difference.notna(), ["label", "current", "reference", "unit", "difference", "scaled_difference"]].copy()
    result.columns = ["항목", "현재값", "기준값", "단위", "차이", "정규화 편차"]
    result["방향"] = result["정규화 편차"].map(lambda x: "기준보다 높음" if x > 0 else "기준보다 낮음" if x < 0 else "기준과 같음")
    return result
