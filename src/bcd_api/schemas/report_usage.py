"""Typed response contracts for grouped collection-usage reporting."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class UsageExportRequest(BaseModel):
    group_by: Literal[
        "item", "title", "shelf", "medium_type", "level", "target_audience", "author", "collection"
    ]
    report_period: Literal[
        "school_year_to_date",
        "calendar_year_to_date",
        "last_7_days",
        "last_30_days",
        "last_365_days",
        "last_730_days",
        "all",
        "custom",
    ] = "school_year_to_date"
    start_date: date | None = None
    end_date: date | None = None
    shelf: list[str] = Field(default_factory=list)
    medium_type: list[str] = Field(default_factory=list)
    level: list[str] = Field(default_factory=list)
    target_audience: list[str] = Field(default_factory=list)
    author: list[str] = Field(default_factory=list)
    collection: list[str] = Field(default_factory=list)
    publication_year_min: int | None = Field(default=None, ge=0, le=9999)
    publication_year_max: int | None = Field(default=None, ge=0, le=9999)
    copy_count_min: float | None = Field(default=None, ge=0)
    copy_count_max: float | None = Field(default=None, ge=0)
    loan_count_min: float | None = Field(default=None, ge=0)
    loan_count_max: float | None = Field(default=None, ge=0)
    loan_count_730d_min: float | None = Field(default=None, ge=0)
    loan_count_730d_max: float | None = Field(default=None, ge=0)
    loan_count_all_min: float | None = Field(default=None, ge=0)
    loan_count_all_max: float | None = Field(default=None, ge=0)
    rotation_730d_min: float | None = Field(default=None, ge=0, le=10000)
    rotation_730d_max: float | None = Field(default=None, ge=0, le=10000)
    rotation_min: float | None = Field(default=None, ge=0, le=10000)
    rotation_max: float | None = Field(default=None, ge=0, le=10000)
    loan_share_min: float | None = Field(default=None, ge=0, le=1)
    loan_share_max: float | None = Field(default=None, ge=0, le=1)
    holdings_share_min: float | None = Field(default=None, ge=0, le=1)
    holdings_share_max: float | None = Field(default=None, ge=0, le=1)
    inactive_proportion_min: float | None = Field(default=None, ge=0, le=1)
    inactive_proportion_max: float | None = Field(default=None, ge=0, le=1)
    crew_score_min: int | None = Field(default=None, ge=0, le=9)
    crew_score_max: int | None = Field(default=None, ge=0, le=9)
    acquired_from: date | None = None
    acquired_to: date | None = None
    include_missing_publication_year: bool = False
    include_missing_acquisition_date: bool = False
    only_missing_last_inventoried_at: bool = False
    language: str | None = Field(default=None, max_length=11)
    condition: Literal["good", "damaged"] | None = None
    reader_age: list[int] = Field(default_factory=list)
    search: str | None = Field(default=None, max_length=200)
    barcodes: list[str] = Field(default_factory=list)
    sort_by: Literal[
        "loans",
        "rotation",
        "copies",
        "titles",
        "loan_share",
        "holdings_share",
        "inactive_proportion",
        "crew_score",
        "label",
    ]
    direction: Literal["asc", "desc"]
    metadata: list[tuple[str, str]] = Field(default_factory=list, max_length=25)
    columns: (
        list[
            Literal[
                "rank",
                "label",
                "title_count",
                "copy_count",
                "loan_count",
                "rotation",
                "loan_share",
                "holdings_share",
                "inactive_copy_count",
                "inactive_proportion",
                "title",
                "item_id",
                "condition",
                "shelf_location",
                "acquisition_date",
                "last_inventoried_at",
                "publication_year",
                "crew_score",
            ]
        ]
        | None
    ) = Field(default=None, min_length=2, max_length=17)
    headers: list[str] = Field(min_length=2, max_length=17)


class UsageComparisonExportRequest(BaseModel):
    group_by: Literal[
        "item", "title", "shelf", "medium_type", "level", "target_audience", "author", "collection"
    ]
    sort_by: Literal[
        "loans",
        "previous_loans",
        "loan_change",
        "rotation",
        "copies",
        "titles",
        "label",
    ]
    direction: Literal["asc", "desc"]
    copy_count_min: float | None = Field(default=None, ge=0)
    copy_count_max: float | None = Field(default=None, ge=0)
    loan_count_730d_min: float | None = Field(default=None, ge=0)
    loan_count_730d_max: float | None = Field(default=None, ge=0)
    loan_count_all_min: float | None = Field(default=None, ge=0)
    loan_count_all_max: float | None = Field(default=None, ge=0)
    rotation_730d_min: float | None = Field(default=None, ge=0, le=10000)
    rotation_730d_max: float | None = Field(default=None, ge=0, le=10000)
    shelf: list[str] = Field(default_factory=list)
    medium_type: list[str] = Field(default_factory=list)
    level: list[str] = Field(default_factory=list)
    target_audience: list[str] = Field(default_factory=list)
    author: list[str] = Field(default_factory=list)
    collection: list[str] = Field(default_factory=list)
    publication_year_min: int | None = Field(default=None, ge=0, le=9999)
    publication_year_max: int | None = Field(default=None, ge=0, le=9999)
    crew_score_min: int | None = Field(default=None, ge=0, le=9)
    crew_score_max: int | None = Field(default=None, ge=0, le=9)
    acquired_from: date | None = None
    acquired_to: date | None = None
    include_missing_publication_year: bool = False
    include_missing_acquisition_date: bool = False
    only_missing_last_inventoried_at: bool = False
    language: str | None = Field(default=None, max_length=11)
    condition: Literal["good", "damaged"] | None = None
    reader_age: list[int] = Field(default_factory=list)
    search: str | None = Field(default=None, max_length=200)
    barcodes: list[str] = Field(default_factory=list)
    report_period: (
        Literal[
            "school_year_to_date",
            "calendar_year_to_date",
            "last_7_days",
            "last_30_days",
            "last_365_days",
            "last_730_days",
            "all",
            "custom",
        ]
        | None
    ) = None
    start_date: date | None = None
    end_date: date | None = None
    comparison_mode: Literal["same_period_last_year", "custom"] | None = None
    current_start_date: date | None = None
    current_end_date: date | None = None
    previous_start_date: date | None = None
    previous_end_date: date | None = None
    metadata: list[tuple[str, str]] = Field(default_factory=list, max_length=25)
    columns: (
        list[
            Literal[
                "rank",
                "label",
                "title",
                "title_count",
                "copy_count",
                "loan_count",
                "rotation",
                "loan_share",
                "holdings_share",
                "inactive_proportion",
                "crew_score",
                "current",
                "previous",
                "loan_change",
            ]
        ]
        | None
    ) = Field(default=None, min_length=2, max_length=14)
    headers: list[str] = Field(min_length=2, max_length=14)


class UsagePeriod(BaseModel):
    name: str
    start_date: str | None
    end_date_exclusive: str | None
    end_date: str | None = None
    observed_at: str | None = None
    direction: str | None = None


class UsagePagination(BaseModel):
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
    total: int | None = Field(ge=0)


class UsageGroup(BaseModel):
    key: str
    label: str | None
    title: str | None = None
    title_id: int | None = None
    authors: list[str] = Field(default_factory=list)
    medium_type: str | None = None
    collection: str | None = None
    series_number: str | int | None = None
    title_count: int = Field(ge=0)
    copy_count: int = Field(ge=0)
    used_title_count: int = Field(ge=0)
    used_copy_count: int = Field(ge=0)
    loan_count: int = Field(ge=0)
    loan_count_730d: int = Field(ge=0)
    loan_count_all: int = Field(ge=0)
    rotation_730d: float | None
    rotation: float | None
    inactive_copy_count: int = Field(ge=0)
    inactive_proportion: float | None
    last_checkout: str | None
    loan_share: float | None
    holdings_share: float | None
    item_id: str | None = None
    condition: str | None = None
    shelf_location: str | None = None
    acquisition_date: str | None = None
    last_inventoried_at: str | None = None
    publication_year: int | None = None
    crew_score: int | None = Field(default=None, ge=0, le=9)
    rank: int = Field(ge=1)


class UsageSummary(BaseModel):
    filtered_copy_count: int = Field(ge=0)
    filtered_title_count: int = Field(ge=0)
    used_copy_count: int = Field(ge=0)
    used_title_count: int = Field(ge=0)
    loan_count: int = Field(ge=0)
    eligible_whole_collection_copy_count: int = Field(ge=0)
    filtered_collection_share: float | None
    missing_acquisition_date_count: int = Field(ge=0)


class UsageAttribution(BaseModel):
    overlapping: bool
    basis: Literal["current_loanable_collection"]


class UsageCoverageField(BaseModel):
    eligible_copy_count: int = Field(ge=0)
    classified_copy_count: int = Field(ge=0)
    missing_copy_count: int = Field(ge=0)
    coverage_rate: float | None
    overlapping: bool


class UsageExclusions(BaseModel):
    total_excluded_copy_count: int = Field(ge=0)
    non_loanable_count: int = Field(ge=0)
    in_repair_count: int = Field(ge=0)
    lost_count: int = Field(ge=0)
    withdrawn_count: int = Field(ge=0)
    reason_counts_overlap: bool


class UsageSnapshotStatus(BaseModel):
    available: bool
    built_at: str | None
    reference_date: str | None = None
    state: Literal["ready", "refresh_required", "error"]
    schema_version: int = Field(ge=0)
    row_count: int = Field(ge=0)
    eligible_copy_count: int = Field(ge=0)
    checkout_count: int = Field(ge=0)


class UsageRotationBin(BaseModel):
    bin: int = Field(ge=0)
    title_count: int = Field(ge=0)
    overflow: bool = False


class UsageMetricBin(BaseModel):
    start: float
    end: float
    count: int = Field(ge=0)


class UsageMetricHistogram(BaseModel):
    min_value: float | None
    max_value: float | None
    value_count: int = Field(ge=0)
    missing_count: int = Field(ge=0)
    bins: list[UsageMetricBin] = Field(default_factory=list)


class UsageReportResponse(BaseModel):
    groups: list[UsageGroup]
    rotation_histogram: list[UsageRotationBin] = Field(default_factory=list)
    metric_histograms: dict[str, UsageMetricHistogram] = Field(default_factory=dict)
    coverage: dict[str, UsageCoverageField]
    exclusions: UsageExclusions
    summary: UsageSummary
    period: UsagePeriod
    group_by: Literal[
        "item", "title", "shelf", "medium_type", "level", "target_audience", "author", "collection"
    ]
    attribution: UsageAttribution
    pagination: UsagePagination
    warnings: list[str]
    source: Literal["snapshot"]
    snapshot: UsageSnapshotStatus


class UsageComparisonMetric(BaseModel):
    loan_count: int = Field(ge=0)
    used_copy_count: int = Field(ge=0)
    used_title_count: int = Field(ge=0)


class UsageComparisonChange(BaseModel):
    count: int
    percent: float | None


class UsageComparisonChanges(BaseModel):
    loan_count: UsageComparisonChange
    used_copy_count: UsageComparisonChange
    used_title_count: UsageComparisonChange


class UsageComparisonGridValue(BaseModel):
    title_count: int = Field(ge=0)
    copy_count: int = Field(ge=0)
    loan_count: int = Field(ge=0)
    rotation: float | None
    loan_share: float | None = None
    holdings_share: float | None = None
    inactive_proportion: float | None = None
    crew_score: int | None = Field(default=None, ge=0, le=9)


class UsageComparisonTrendPoint(BaseModel):
    start_date: str
    end_date: str
    loan_count: int = Field(ge=0)
    rotation: float | None
    loan_share: float | None
    inactive_proportion: float | None


class UsageComparisonGridGroup(BaseModel):
    key: str
    label: str | None
    title: str | None = None
    title_id: int | None = None
    authors: list[str] = Field(default_factory=list)
    medium_type: str | None = None
    collection: str | None = None
    series_number: str | int | None = None
    item_id: str | None = None
    rank: int = Field(ge=1)
    current: UsageComparisonGridValue
    previous: UsageComparisonGridValue
    loan_change: int
    trend: list[UsageComparisonTrendPoint] = Field(default_factory=list)


class UsageComparisonResponse(BaseModel):
    current_period: UsagePeriod
    previous_period: UsagePeriod
    current: UsageComparisonMetric
    previous: UsageComparisonMetric
    changes: UsageComparisonChanges
    groups: list[UsageComparisonGridGroup] = Field(default_factory=list)
    group_by: Literal[
        "item", "title", "shelf", "medium_type", "level", "target_audience", "author", "collection"
    ] = "medium_type"
    sort_by: Literal[
        "loans",
        "previous_loans",
        "loan_change",
        "rotation",
        "copies",
        "titles",
        "label",
    ] = "label"
    pagination: UsagePagination | None = None
    attribution: UsageAttribution
    warnings: list[str]


class UsageFacetOption(BaseModel):
    key: str
    label: str | None
    copy_count: int = Field(ge=0)
    facet_value: float | None = None


class UsageFacetResponse(BaseModel):
    field: Literal[
        "shelf",
        "reader_age",
        "medium_type",
        "level",
        "target_audience",
        "author",
        "collection",
        "language",
        "condition",
        "publication_year",
        "acquisition_year",
        "crew_score",
    ]
    options: list[UsageFacetOption]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
    source: Literal["snapshot"]
