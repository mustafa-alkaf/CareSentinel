"""Population health, as seen from outside the clinic.

Everything under `/surveillance` is de-identified at rest (ADR 0019) and suppressed on the way out
(ADR 0020). The route's only job is to make sure the second one cannot be skipped: it reads the
true series, passes it through `suppress` with the threshold from the reviewed definitions file,
and returns the published form. There is no parameter that turns that off, and no endpoint that
returns a `Series`.
"""

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.security import Role
from app.core.time import utc_now
from app.db.session import get_db
from app.models.surveillance import ALL_PRESENTATIONS, ALL_SOURCES, EventSource
from app.schemas.surveillance import (
    CountSeries,
    ForecastAccuracy,
    ForecastDay,
    ForecastRead,
    SignalPage,
    SignalRead,
    SurveillanceDefinitions,
    SyndromeRead,
)
from app.services import counts, forecast, signals
from app.services.detection import Detector
from app.services.scheduling import local_date
from app.services.signals import STREAMS
from app.services.syndromes import SyndromeCatalogue, get_syndromes

#: The longest span one request may ask for. Not a performance limit: a very long window asked for
#: by district is a table wide enough to start differencing its own margins.
MAX_DAYS = 400

#: History read behind a forecast. Long enough for a weekday pattern and a few held-out
#: windows to measure it against; short enough that last winter is not in the trend.
FORECAST_HISTORY_DAYS = 180

router = APIRouter(
    prefix="/surveillance",
    tags=["population health"],
    dependencies=[Depends(require_roles(Role.PUBLIC_HEALTH_ANALYST, Role.CLINIC_ADMIN))],
)
Db = Annotated[Session, Depends(get_db)]
Definitions = Annotated[SyndromeCatalogue, Depends(get_syndromes)]


@router.get("/definitions", response_model=SurveillanceDefinitions)
def definitions(catalogue: Definitions):
    """What every count in this API was counted under. Read this before reading a series."""
    return SurveillanceDefinitions(
        version=catalogue.version,
        notice=catalogue.notice,
        age_bands=list(catalogue.bands),
        minimum_count=catalogue.privacy.minimum_count,
        syndromes=[
            SyndromeRead(
                key=syndrome.key,
                label=syndrome.label,
                definition=syndrome.definition,
                symptoms=[sorted(clause) for clause in syndrome.clauses],
                icd10=list(syndrome.icd10),
            )
            for syndrome in catalogue.syndromes
        ],
    )


@router.get("/counts", response_model=CountSeries)
def count_series(
    db: Db,
    catalogue: Definitions,
    syndrome: str = Query(ALL_PRESENTATIONS, description="A syndrome key, or all_presentations"),
    starting: date | None = Query(None, description="First day; defaults to 90 days before ending"),
    ending: date | None = Query(None, description="Last day; defaults to today"),
    source: EventSource | None = Query(None, description="Triage only, visits only, or both"),
    interval: counts.Interval = Query(counts.Interval.DAY),
    dimension: counts.Dimension | None = Query(None, description="Break each bucket down by one of these"),
):
    """A syndrome over time, suppressed.

    A count of zero is a count; a count below the publishable minimum is `null` with the reason
    beside it, and so is whichever other count would otherwise give it away.
    """
    if syndrome != ALL_PRESENTATIONS and syndrome not in catalogue.keys:
        raise HTTPException(status_code=404, detail=f"{syndrome!r} is not a syndrome in {catalogue.version}")

    last = ending or local_date(utc_now())
    first = starting or last - timedelta(days=89)
    if first > last:
        raise HTTPException(status_code=422, detail="the series ends before it starts")
    if (last - first).days + 1 > MAX_DAYS:
        raise HTTPException(status_code=422, detail=f"ask for at most {MAX_DAYS} days at a time")
    if dimension is counts.Dimension.DISTRICT and source is EventSource.TRIAGE:
        raise HTTPException(
            status_code=422,
            detail="a triage has no district: nobody has been identified when it is recorded",
        )

    true = counts.series(
        db,
        syndrome=syndrome,
        starting=first,
        ending=last,
        source=source,
        interval=interval,
        dimension=dimension,
    )
    published = counts.suppress(true, minimum_count=catalogue.privacy.minimum_count)
    return CountSeries.of(published, definitions_version=catalogue.version)


@router.get("/signals", response_model=SignalPage)
def outbreak_signals(
    db: Db,
    catalogue: Definitions,
    starting: date | None = Query(None, description="First day; defaults to 30 days before ending"),
    ending: date | None = Query(None, description="Last day; defaults to today"),
    syndrome: str | None = Query(None, description="One syndrome, or all of them"),
    stream: str | None = Query(None, description="triage, encounter, or all"),
    detector: Detector | None = Query(None, description="One method, or all of them"),
):
    """Alarms recorded by the detectors, most recent day first.

    These are what the methods said, kept as they said it. An alarm is a count above a baseline:
    it is not an outbreak, it has not been reviewed by anybody, and the detectors disagree with
    each other on purpose.
    """
    if syndrome is not None and syndrome != ALL_PRESENTATIONS and syndrome not in catalogue.keys:
        raise HTTPException(status_code=404, detail=f"{syndrome!r} is not a syndrome in {catalogue.version}")
    if stream is not None and stream not in STREAMS:
        raise HTTPException(status_code=422, detail=f"stream must be one of {', '.join(STREAMS)}")

    last = ending or local_date(utc_now())
    first = starting or last - timedelta(days=29)
    if first > last:
        raise HTTPException(status_code=422, detail="the span ends before it starts")
    if (last - first).days + 1 > MAX_DAYS:
        raise HTTPException(status_code=422, detail=f"ask for at most {MAX_DAYS} days at a time")

    found = signals.signals(db, starting=first, ending=last, syndrome=syndrome, stream=stream, detector=detector)
    return SignalPage(starting=first, ending=last, items=[SignalRead.model_validate(row) for row in found])


@router.get("/forecast", response_model=ForecastRead)
def forecast_series(
    db: Db,
    catalogue: Definitions,
    syndrome: str = Query(ALL_PRESENTATIONS),
    source: EventSource | None = Query(None),
    horizon: int = Query(7, ge=1, le=forecast.MAX_HORIZON),
    method: forecast.Method = Query(forecast.Method.POISSON),
    ending: date | None = Query(None, description="Forecast from this day; defaults to today"),
):
    """The next few days, if nothing changes.

    Fitted on the true counts, like detection (ADR 0020), and then suppressed on the same rule: an
    expected count below the publishable minimum is a small count by another name, so it is
    withheld with its reason rather than published as a decimal.
    """
    if syndrome != ALL_PRESENTATIONS and syndrome not in catalogue.keys:
        raise HTTPException(status_code=404, detail=f"{syndrome!r} is not a syndrome in {catalogue.version}")

    last = ending or local_date(utc_now())
    observed = counts.series(
        db,
        syndrome=syndrome,
        starting=last - timedelta(days=FORECAST_HISTORY_DAYS),
        ending=last,
        source=source,
    )
    series = [forecast.Observation(on=point.starting, count=point.total) for point in observed.points]
    since = signals.recording_since(db, source.value if source else ALL_SOURCES)
    if since is not None:
        series = [item for item in series if item.on >= since]

    try:
        # The forecast and the error it has made, computed once per distinct history and then
        # reused: the backtest fits the model at twenty origins, and the answer belongs to the
        # history rather than to the request that asked for it (see app/services/forecast.py).
        projected = forecast.projection(series, horizon=horizon, method=method)
    except forecast.NotEnoughHistory as absent:
        raise HTTPException(status_code=422, detail=str(absent)) from absent
    made, measured = projected.forecast, projected.accuracy

    minimum = catalogue.privacy.minimum_count
    return ForecastRead(
        syndrome=syndrome,
        source=source,
        method=made.method.value,
        interval=made.interval,
        horizon=horizon,
        history=made.history,
        accuracy=None
        if measured is None
        else ForecastAccuracy(
            origins=measured.origins,
            mean_absolute_error=measured.mean_absolute_error,
            root_mean_square_error=measured.root_mean_square_error,
            coverage=measured.coverage,
            claimed_coverage=measured.claimed,
        ),
        days=[
            ForecastDay(on=day.on, expected=round(day.expected, 2), lower=day.lower, upper=day.upper)
            if day.expected >= minimum
            else ForecastDay(on=day.on, withheld=counts.BELOW_MINIMUM)
            for day in made.days
        ],
    )
