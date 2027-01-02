"""Validated capture inputs and immutable OCR observations."""

from .source import AnalysisSource, AnalysisSourceError, SourceScreen, load_analysis_source
from .ocr import OCRLine, OCRPage
from .ocr_serialization import load_ocr_page, save_ocr_page
from .surya_adapter import adapt_surya_page
from .surya_execution import SuryaBatchResult, SuryaExecutionError, run_surya_batch
from .ocr_artifacts import (
    OCRArtifact, OCRArtifactError, OCRInventory,
    inspect_ocr_artifacts, load_ocr_artifact, save_ocr_artifact,
)
from .ocr_workflow import OCRPlan, OCRRunResult, compress_indices, plan_ocr, run_ocr

__all__ = [
    "AnalysisSource",
    "AnalysisSourceError",
    "SourceScreen",
    "load_analysis_source",
    "OCRLine",
    "OCRPage",
    "load_ocr_page",
    "save_ocr_page",
    "adapt_surya_page",
    "SuryaBatchResult",
    "SuryaExecutionError",
    "run_surya_batch",
    "OCRArtifact",
    "OCRArtifactError",
    "OCRInventory",
    "save_ocr_artifact",
    "load_ocr_artifact",
    "inspect_ocr_artifacts",
    "OCRPlan",
    "OCRRunResult",
    "compress_indices",
    "plan_ocr",
    "run_ocr",
]
