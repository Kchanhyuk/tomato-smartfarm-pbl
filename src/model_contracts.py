"""조원 모델 통합용 계약. 모델 파일 로드·추론은 아직 구현하지 않는다."""
from dataclasses import dataclass
from typing import Any, Mapping, Protocol


@dataclass(frozen=True)
class ModelResponse:
    status: str
    message: str
    model_version: str | None = None
    output: Mapping[str, Any] | None = None


class ModelAdapter(Protocol):
    """담당자와 변수·단위·집계 기간을 합의한 뒤 구현할 연결부."""
    required_variables: tuple[str, ...]
    units: Mapping[str, str]
    aggregation: Mapping[str, str]

    def analyse(self, farm_data: Mapping[str, Any]) -> ModelResponse:
        ...


MODEL_INFO = {
    "수확량 영향 요인 분석": ("승현", "요인별 관련 방향·크기·불확실성 및 평가 결과"),
    "수확량 예측": ("혜리", "예측 수확량·단위·기간 및 평가 결과"),
    "생육 이상 진단": ("민성", "정상/부진·클래스 정의·지원되는 경우 확률 및 평가 결과"),
}


def model_status(name):
    if name not in MODEL_INFO:
        raise ValueError("등록되지 않은 모델입니다")
    return ModelResponse("not_connected", "모델 미연동 · 담당자 모델과 입력 계약을 받은 후 연결합니다.")
