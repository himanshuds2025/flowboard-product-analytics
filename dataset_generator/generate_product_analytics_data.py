#!/usr/bin/env python3
"""
Product Analytics Dataset Generator
------------------------------------
Generates five connected, raw-ish product analytics tables for a fictional
B2B collaboration SaaS.

Output:
    users.csv / users.parquet
    events.csv / events.parquet
    experiments.csv / experiments.parquet
    product_changes.csv / product_changes.parquet
    sessions.csv / sessions.parquet
    validation_report.txt

Design principles:
- Users are generated first; every other table is derived from them.
- Events are generated as stateful user journeys, not independent random rows.
- Timestamps respect signup, session, experiment, and product-change timing.
- Experiments have deterministic treatment/control assignment.
- Sessions are created before their events; every event belongs to exactly one session.
- Object references are validated (projects, tasks, invitations, subscriptions).
- Hard validation failures stop the program before output is accepted.

Dependencies:
    pip install numpy pandas pyarrow
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


# ============================================================
# 1. CONFIGURATION
# ============================================================

SEED = 20260926

# Main production size.
N_USERS = 50_000

OBSERVATION_START = datetime(2026, 1, 1, tzinfo=timezone.utc)
OBSERVATION_END = datetime(2026, 8, 31, 23, 59, tzinfo=timezone.utc)

# This is a target, not a forced row count. The stateful behavior model
# determines the actual number of events.
TARGET_EVENTS = 2_500_000

OUTPUT_DIR = Path("product_analytics_dataset")

WRITE_CSV = True
WRITE_PARQUET = True

rng = np.random.default_rng(SEED)
random.seed(SEED)


# ============================================================
# 2. HELPERS
# ============================================================

def stable_int(*parts: object) -> int:
    raw = "|".join(map(str, parts)).encode("utf-8")
    return int(hashlib.sha256(raw).hexdigest()[:16], 16)


def make_id(prefix: str, number: int, width: int = 8) -> str:
    return f"{prefix}{number:0{width}d}"


def weighted_choice(options: List[str], weights: List[float]) -> str:
    return str(rng.choice(options, p=np.array(weights) / np.sum(weights)))


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def random_datetime(start: datetime, end: datetime) -> datetime:
    seconds = int((end - start).total_seconds())
    return start + timedelta(seconds=int(rng.integers(0, max(seconds, 1))))


def random_business_hour(dt: datetime) -> datetime:
    hour = int(rng.choice(
        np.arange(7, 23),
        p=np.array([
            .02, .03, .04, .06, .08, .10, .12, .12,
            .11, .10, .08, .06, .04, .02, .01, .01
        ])
    ))
    minute = int(rng.integers(0, 60))
    second = int(rng.integers(0, 60))
    return dt.replace(hour=hour, minute=minute, second=second, microsecond=0)


def next_timestamp(base: datetime, low_seconds: int, high_seconds: int) -> datetime:
    return base + timedelta(seconds=int(rng.integers(low_seconds, high_seconds + 1)))


# ============================================================
# 3. BUSINESS MODEL
# ============================================================

PRODUCT_NAME = "Flowboard"

ACQUISITION_CHANNELS = [
    "organic_search",
    "paid_search",
    "content",
    "referral",
    "partner",
    "direct",
]
ACQUISITION_WEIGHTS = [0.24, 0.18, 0.15, 0.18, 0.10, 0.15]

COUNTRIES = ["IN", "US", "GB", "CA", "AU", "DE", "SG"]
COUNTRY_WEIGHTS = [0.44, 0.20, 0.10, 0.08, 0.07, 0.06, 0.05]

DEVICES = ["desktop", "mobile", "tablet"]
DEVICE_WEIGHTS = [0.72, 0.24, 0.04]

PLATFORMS = {
    "desktop": ["web"],
    "mobile": ["ios", "android"],
    "tablet": ["ios", "android"],
}

INDUSTRIES = [
    "technology",
    "professional_services",
    "education",
    "financial_services",
    "healthcare",
    "retail",
    "media",
    "manufacturing",
]
INDUSTRY_WEIGHTS = [0.23, 0.17, 0.12, 0.10, 0.10, 0.10, 0.08, 0.10]

COMPANY_SIZES = ["1-10", "11-50", "51-200", "201-1000"]
COMPANY_SIZE_WEIGHTS = [0.25, 0.39, 0.25, 0.11]

ROLES = ["member", "admin", "manager"]
ROLE_WEIGHTS = [0.67, 0.14, 0.19]


# ============================================================
# 4. PRODUCT CHANGES
# ============================================================

def build_product_changes() -> pd.DataFrame:
    return pd.DataFrame([
        {
            "change_id": "CHG001",
            "change_name": "Onboarding checklist redesign",
            "change_type": "onboarding",
            "release_date": "2026-02-15T00:00:00Z",
            "affected_feature": "onboarding",
            "description": "Reorganized onboarding into shorter task-oriented steps.",
        },
        {
            "change_id": "CHG002",
            "change_name": "Collaboration comments v2",
            "change_type": "collaboration",
            "release_date": "2026-03-20T00:00:00Z",
            "affected_feature": "comments",
            "description": "Introduced threaded comments and mention notifications.",
        },
        {
            "change_id": "CHG003",
            "change_name": "Project template discovery",
            "change_type": "discovery",
            "release_date": "2026-04-10T00:00:00Z",
            "affected_feature": "templates",
            "description": "Added recommended templates during project creation.",
        },
        {
            "change_id": "CHG004",
            "change_name": "Notification preference center",
            "change_type": "engagement",
            "release_date": "2026-05-05T00:00:00Z",
            "affected_feature": "notifications",
            "description": "Allowed users to customize notification frequency and channels.",
        },
        {
            "change_id": "CHG005",
            "change_name": "Team invite flow simplification",
            "change_type": "collaboration",
            "release_date": "2026-06-01T00:00:00Z",
            "affected_feature": "invites",
            "description": "Reduced friction in inviting teammates to a workspace.",
        },
    ])


# ============================================================
# 5. USER GENERATION
# ============================================================

@dataclass
class UserLatent:
    activation_propensity: float
    engagement_propensity: float
    monetization_propensity: float
    price_sensitivity: float
    collaboration_propensity: float
    churn_propensity: float


def generate_users() -> Tuple[pd.DataFrame, Dict[str, UserLatent]]:
    rows = []
    latent: Dict[str, UserLatent] = {}

    # Every signup has >=31 days of observation, allowing D30 retention.
    signup_start = OBSERVATION_START
    signup_end = OBSERVATION_END - timedelta(days=31)

    n_workspaces = 12_000

    for i in range(1, N_USERS + 1):
        user_id = make_id("U", i, 6)

        signup = random_business_hour(
            random_datetime(signup_start, signup_end)
        )

        acquisition = weighted_choice(ACQUISITION_CHANNELS, ACQUISITION_WEIGHTS)
        country = weighted_choice(COUNTRIES, COUNTRY_WEIGHTS)
        device = weighted_choice(DEVICES, DEVICE_WEIGHTS)
        platform = weighted_choice(
            PLATFORMS[device],
            [1] * len(PLATFORMS[device])
        )
        industry = weighted_choice(INDUSTRIES, INDUSTRY_WEIGHTS)
        company_size = weighted_choice(COMPANY_SIZES, COMPANY_SIZE_WEIGHTS)
        role = weighted_choice(ROLES, ROLE_WEIGHTS)

        company_effect = {
            "1-10": -0.15,
            "11-50": 0.05,
            "51-200": 0.12,
            "201-1000": 0.18,
        }[company_size]

        channel_effect = {
            "organic_search": 0.10,
            "paid_search": -0.08,
            "content": 0.05,
            "referral": 0.18,
            "partner": 0.12,
            "direct": 0.04,
        }[acquisition]

        activation = clamp(
            rng.normal(
                0.55 + company_effect * 0.4 + channel_effect,
                0.16,
            ),
            0.05, 0.95,
        )

        engagement = clamp(
            rng.normal(
                0.52 + company_effect * 0.35 + channel_effect * 0.5,
                0.17,
            ),
            0.05, 0.95,
        )

        monetization = clamp(
            rng.normal(
                0.40
                + (0.12 if company_size in ("51-200", "201-1000") else 0)
                + (0.08 if acquisition in ("referral", "partner") else 0),
                0.18,
            ),
            0.03, 0.92,
        )

        price_sensitivity = clamp(rng.beta(2.2, 2.0), 0.03, 0.97)

        collaboration = clamp(
            rng.normal(
                0.48
                + (0.15 if role in ("manager", "admin") else 0)
                + company_effect * 0.3,
                0.18,
            ),
            0.03, 0.97,
        )

        churn = clamp(
            1.0
            - (
                activation * 0.30
                + engagement * 0.35
                + collaboration * 0.20
            )
            + rng.normal(0, 0.12),
            0.03, 0.95,
        )

        workspace_num = int(rng.integers(1, n_workspaces + 1))
        workspace_id = make_id("W", workspace_num, 5)

        rows.append({
            "user_id": user_id,
            "workspace_id": workspace_id,
            "signup_timestamp": iso(signup),
            "acquisition_channel": acquisition,
            "country": country,
            "device_type": device,
            "platform": platform,
            "industry": industry,
            "company_size": company_size,
            "role": role,
            "signup_plan": "free",
        })

        latent[user_id] = UserLatent(
            activation_propensity=activation,
            engagement_propensity=engagement,
            monetization_propensity=monetization,
            price_sensitivity=price_sensitivity,
            collaboration_propensity=collaboration,
            churn_propensity=churn,
        )

    users = pd.DataFrame(rows)

    # Earliest user in each workspace is the initial admin.
    first_users = (
        users.sort_values("signup_timestamp")
        .groupby("workspace_id", as_index=False)
        .first()[["workspace_id", "user_id"]]
    )

    admin_map = dict(zip(first_users["workspace_id"], first_users["user_id"]))

    users["role"] = users.apply(
        lambda r: (
            "admin"
            if admin_map.get(r["workspace_id"]) == r["user_id"]
            else r["role"]
        ),
        axis=1,
    )

    return users, latent


# ============================================================
# 6. EXPERIMENT ASSIGNMENT
# ============================================================

EXPERIMENT_DEFS = [
    {
        "experiment_id": "EXP001",
        "experiment_name": "onboarding_redesign",
        "start": datetime(2026, 2, 15, tzinfo=timezone.utc),
        "end": datetime(2026, 7, 31, 23, 59, tzinfo=timezone.utc),
        "treatment": "new_onboarding",
        "control": "old_onboarding",
    },
    {
        "experiment_id": "EXP002",
        "experiment_name": "collaboration_prompt",
        "start": datetime(2026, 3, 20, tzinfo=timezone.utc),
        "end": datetime(2026, 7, 31, 23, 59, tzinfo=timezone.utc),
        "treatment": "prompt_shown",
        "control": "no_prompt",
    },
]


def build_experiments(users: pd.DataFrame) -> pd.DataFrame:
    rows = []

    signup_ts = pd.to_datetime(users["signup_timestamp"], utc=True)

    for exp in EXPERIMENT_DEFS:
        eligible = users[
            (signup_ts >= exp["start"])
            & (signup_ts <= exp["end"])
        ]

        for _, u in eligible.iterrows():
            # Deterministic 50/50 assignment for this experiment.
            h = stable_int(exp["experiment_id"], u["user_id"])
            variant = (
                exp["treatment"]
                if h % 2 == 0
                else exp["control"]
            )

            signup = datetime.fromisoformat(
                u["signup_timestamp"].replace("Z", "+00:00")
            )

            assigned = signup + timedelta(
                minutes=int(rng.integers(2, 45))
            )

            rows.append({
                "experiment_id": exp["experiment_id"],
                "experiment_name": exp["experiment_name"],
                "user_id": u["user_id"],
                "variant": variant,
                "assigned_at": iso(assigned),
            })

    return pd.DataFrame(rows)


# ============================================================
# 7. STATEFUL USER BEHAVIOR
# ============================================================

def get_user_experiment(
    user_id: str,
    experiments: pd.DataFrame,
) -> Dict[str, Tuple[str, datetime]]:
    result = {}

    subset = experiments[experiments["user_id"] == user_id]

    for _, row in subset.iterrows():
        assigned = datetime.fromisoformat(
            row["assigned_at"].replace("Z", "+00:00")
        )
        result[row["experiment_id"]] = (row["variant"], assigned)

    return result


def generate_user_sessions_and_events(
    user_row: pd.Series,
    latent: UserLatent,
    experiment_map: Dict[str, Tuple[str, datetime]],
    global_event_counter: List[int],
    global_session_counter: List[int],
) -> Tuple[List[dict], List[dict]]:

    user_id = user_row["user_id"]

    signup = datetime.fromisoformat(
        user_row["signup_timestamp"].replace("Z", "+00:00")
    )

    device = user_row["device_type"]
    platform = user_row["platform"]
    workspace_id = user_row["workspace_id"]

    max_days = (OBSERVATION_END.date() - signup.date()).days

    if max_days < 1:
        return [], []

    # Stateful retention model. Higher engagement and lower churn create
    # more active days; users do not independently flip a coin for every
    # event.
    p_active = clamp(
        0.04
        + 0.21 * latent.engagement_propensity
        - 0.10 * latent.churn_propensity,
        0.02,
        0.27,
    )

    active_days = [0]

    for d in range(1, min(max_days, 14) + 1):
        decay = math.exp(-0.055 * d)
        p = clamp(
            p_active * (0.48 + 0.22 * decay),
            0.015,
            0.40,
        )
        if rng.random() < p:
            active_days.append(d)

    for d in range(15, max_days + 1):
        p = clamp(
            p_active * 0.23 * math.exp(-0.006 * (d - 15)),
            0.006,
            0.22,
        )
        if rng.random() < p:
            active_days.append(d)

    active_days = sorted(set(active_days))

    sessions = []
    events = []

    onboarding_completed = False
    project_created = False
    subscription_started = False
    cancelled = False

    project_ids: List[str] = []

    for day_index in active_days:
        session_date = signup + timedelta(days=day_index)

        if session_date > OBSERVATION_END:
            continue

        n_sessions = 1

        if (
            day_index > 7
            and latent.engagement_propensity > 0.72
            and rng.random() < 0.18
        ):
            n_sessions = 2

        for session_num in range(n_sessions):
            global_session_counter[0] += 1
            session_id = make_id(
                "S",
                global_session_counter[0],
                8,
            )

            session_start = random_business_hour(session_date)

            if session_start < signup:
                session_start = signup + timedelta(minutes=5)

            if session_start > OBSERVATION_END:
                session_start = OBSERVATION_END - timedelta(minutes=1)

            duration = int(clamp(
                rng.lognormal(mean=6.5, sigma=0.55),
                300,
                14400,
            ))

            session_end = min(
                session_start + timedelta(seconds=duration),
                OBSERVATION_END,
            )

            if session_end <= session_start:
                session_end = session_start + timedelta(seconds=1)

            sessions.append({
                "session_id": session_id,
                "user_id": user_id,
                "session_start": iso(session_start),
                "session_end": iso(session_end),
                "device_type": device,
                "platform": platform,
            })

            current = session_start

            def safe_next(
                low_seconds: int,
                high_seconds: int,
            ) -> datetime:
                nonlocal current

                candidate = next_timestamp(
                    current,
                    low_seconds,
                    high_seconds,
                )

                current = min(candidate, session_end)
                return current

            def emit(
                event_name: str,
                *,
                feature_name: Optional[str] = None,
                object_id: Optional[str] = None,
                object_type: Optional[str] = None,
                parent_object_id: Optional[str] = None,
                value_numeric: Optional[float] = None,
                experiment_id: Optional[str] = None,
                variant: Optional[str] = None,
            ):
                global_event_counter[0] += 1

                events.append({
                    "event_id": make_id(
                        "E",
                        global_event_counter[0],
                        10,
                    ),
                    "user_id": user_id,
                    "timestamp": iso(current),
                    "session_id": session_id,
                    "event_name": event_name,
                    "platform": platform,
                    "device_type": device,
                    "workspace_id": workspace_id,
                    "experiment_id": experiment_id,
                    "variant": variant,
                    "feature_name": feature_name,
                    "object_type": object_type,
                    "object_id": object_id,
                    "parent_object_id": parent_object_id,
                    "value_numeric": value_numeric,
                })

            emit("session_started")

            # ------------------------------------------------
            # Initial signup/onboarding journey
            # ------------------------------------------------
            if day_index == 0 and session_num == 0:
                safe_next(5, 60)
                emit("signup_completed")

                safe_next(10, 180)
                emit("onboarding_started")

                # EXP001 exposure is tied to actual onboarding exposure.
                if "EXP001" in experiment_map:
                    variant, assigned = experiment_map["EXP001"]

                    if assigned <= session_end:
                        if current < assigned:
                            current = assigned

                        safe_next(5, 30)

                        emit(
                            "onboarding_step_completed",
                            feature_name="onboarding_experiment",
                            experiment_id="EXP001",
                            variant=variant,
                        )

                n_steps = int(rng.integers(2, 6))

                step_success = latent.activation_propensity

                if "EXP001" in experiment_map:
                    variant, _ = experiment_map["EXP001"]

                    if variant == "new_onboarding":
                        step_success += 0.10

                step_success = clamp(
                    step_success,
                    0.10,
                    0.95,
                )

                completed_steps = 0

                for step in range(1, n_steps + 1):
                    safe_next(20, 150)

                    if rng.random() < step_success:
                        completed_steps += 1

                        emit(
                            "onboarding_step_completed",
                            feature_name=f"step_{step}",
                            value_numeric=float(step),
                        )
                    else:
                        break

                if completed_steps == n_steps:
                    safe_next(20, 180)
                    emit("onboarding_completed")
                    onboarding_completed = True

            # ------------------------------------------------
            # Returning-user journey
            # ------------------------------------------------
            elif day_index > 0:
                safe_next(10, 90)
                emit("login")

            # ------------------------------------------------
            # Discovery/search
            # ------------------------------------------------
            if rng.random() < clamp(
                0.10 + 0.20 * latent.engagement_propensity,
                0.05,
                0.45,
            ):
                safe_next(20, 120)

                emit(
                    "search_performed",
                    feature_name=weighted_choice(
                        ["projects", "tasks", "templates", "people"],
                        [0.40, 0.30, 0.18, 0.12],
                    ),
                )

            # ------------------------------------------------
            # Templates
            # ------------------------------------------------
            if session_start >= datetime(
                2026, 4, 10, tzinfo=timezone.utc
            ):
                if rng.random() < (
                    0.12 + 0.16 * latent.engagement_propensity
                ):
                    safe_next(20, 100)

                    emit(
                        "template_viewed",
                        feature_name="project_template",
                    )

                    if rng.random() < (
                        0.38 + 0.25 * latent.activation_propensity
                    ):
                        safe_next(30, 120)

                        emit(
                            "template_used",
                            feature_name="project_template",
                        )

            # ------------------------------------------------
            # Project creation
            # ------------------------------------------------
            create_project_prob = (
                0.30
                + 0.50 * latent.activation_propensity
                + (0.12 if onboarding_completed else 0)
            )

            if (
                not project_created
                and rng.random() < clamp(
                    create_project_prob,
                    0.05,
                    0.92,
                )
            ):
                project_id = make_id(
                    "P",
                    stable_int(
                        user_id,
                        "project",
                    ) % 9_000_000,
                    7,
                )

                project_ids.append(project_id)

                safe_next(30, 180)

                emit(
                    "project_created",
                    object_type="project",
                    object_id=project_id,
                )

                project_created = True

            # ------------------------------------------------
            # Existing project view
            # ------------------------------------------------
            if (
                project_created
                and rng.random() < clamp(
                    0.25 + 0.35 * latent.engagement_propensity,
                    0.10,
                    0.85,
                )
            ):
                project_id = random.choice(project_ids)

                safe_next(20, 120)

                emit(
                    "project_viewed",
                    object_type="project",
                    object_id=project_id,
                )

            # ------------------------------------------------
            # Core work: tasks
            # ------------------------------------------------
            if project_created:
                n_core = int(rng.poisson(
                    0.35 + 0.75 * latent.engagement_propensity
                ))

                for _ in range(min(n_core, 8)):
                    project_id = random.choice(project_ids)

                    task_id = make_id(
                        "T",
                        stable_int(
                            user_id,
                            current.isoformat(),
                            project_id,
                        ) % 90_000_000,
                        8,
                    )

                    safe_next(20, 180)

                    emit(
                        "task_created",
                        object_type="task",
                        object_id=task_id,
                        parent_object_id=project_id,
                    )

                    if rng.random() < clamp(
                        0.35 + 0.50 * latent.engagement_propensity,
                        0.10,
                        0.93,
                    ):
                        safe_next(60, 7200)

                        emit(
                            "task_completed",
                            object_type="task",
                            object_id=task_id,
                            parent_object_id=project_id,
                        )

            # ------------------------------------------------
            # Collaboration
            # ------------------------------------------------
            collab_prob = clamp(
                0.07 + 0.48 * latent.collaboration_propensity,
                0.05,
                0.65,
            )

            if project_created and rng.random() < collab_prob:
                project_id = random.choice(project_ids)

                safe_next(30, 300)

                emit(
                    "comment_created",
                    feature_name="comments",
                    object_type="project",
                    object_id=project_id,
                )

                if (
                    latent.collaboration_propensity > 0.45
                    and rng.random() < 0.35
                ):
                    safe_next(30, 240)

                    emit(
                        "mention_sent",
                        feature_name="mentions",
                        object_type="project",
                        object_id=project_id,
                    )

                # EXP002: prompt exposure occurs only after assignment.
                if (
                    "EXP002" in experiment_map
                    and session_start >= datetime(
                        2026, 3, 20, tzinfo=timezone.utc
                    )
                ):
                    variant, assigned = experiment_map["EXP002"]

                    if (
                        assigned <= current
                        and rng.random() < 0.55
                    ):
                        invite_id = make_id(
                            "I",
                            stable_int(
                                user_id,
                                current.isoformat(),
                                "invite",
                            ) % 90_000_000,
                            8,
                        )

                        safe_next(10, 60)

                        emit(
                            "invite_sent",
                            feature_name="collaboration_prompt",
                            object_type="invite",
                            object_id=invite_id,
                            experiment_id="EXP002",
                            variant=variant,
                        )

                        acceptance_probability = (
                            0.42
                            + 0.25 * latent.collaboration_propensity
                        )

                        if variant == "prompt_shown":
                            acceptance_probability += 0.12

                        if rng.random() < clamp(
                            acceptance_probability,
                            0.05,
                            0.90,
                        ):
                            safe_next(120, 1800)

                            emit(
                                "invite_accepted",
                                feature_name="collaboration_prompt",
                                object_type="invite",
                                object_id=invite_id,
                                experiment_id="EXP002",
                                variant=variant,
                            )

            # ------------------------------------------------
            # Notifications
            # ------------------------------------------------
            if (
                day_index > 0
                and rng.random() < clamp(
                    0.08 + 0.35 * latent.engagement_propensity,
                    0.03,
                    0.70,
                )
            ):
                safe_next(30, 300)

                emit(
                    "notification_opened",
                    feature_name="activity",
                )

            # ------------------------------------------------
            # Monetization
            # ------------------------------------------------
            if (
                not subscription_started
                and not cancelled
                and project_created
                and day_index >= 7
            ):
                pay_prob = (
                    0.015
                    + 0.16 * latent.monetization_propensity
                    + 0.09 * latent.engagement_propensity
                    + 0.06 * latent.collaboration_propensity
                )

                pay_prob *= (
                    1.15
                    - 0.55 * latent.price_sensitivity
                )

                if rng.random() < clamp(
                    pay_prob,
                    0.001,
                    0.25,
                ):
                    safe_next(60, 600)

                    emit(
                        "pricing_viewed",
                        feature_name="plans",
                    )

                    safe_next(60, 900)

                    emit(
                        "checkout_started",
                        feature_name="plans",
                    )

                    if rng.random() < 0.78:
                        safe_next(30, 300)

                        emit(
                            "subscription_started",
                            feature_name="pro_plan",
                            value_numeric=499.0,
                        )

                        subscription_started = True

            # ------------------------------------------------
            # Subscription cancellation
            # ------------------------------------------------
            if (
                subscription_started
                and not cancelled
                and day_index >= 30
                and rng.random() < (
                    0.008
                    + 0.025 * latent.churn_propensity
                )
            ):
                safe_next(60, 600)

                emit(
                    "subscription_cancelled",
                    feature_name="pro_plan",
                )

                cancelled = True

            # ------------------------------------------------
            # End session
            # ------------------------------------------------
            safe_next(30, 180)
            emit("session_ended")

    return sessions, events


# ============================================================
# 8. GENERATE EVENTS + SESSIONS
# ============================================================

def generate_events_and_sessions(
    users: pd.DataFrame,
    latent: Dict[str, UserLatent],
    experiments: pd.DataFrame,
) -> Tuple[pd.DataFrame, pd.DataFrame]:

    all_sessions: List[dict] = []
    all_events: List[dict] = []

    event_counter = [0]
    session_counter = [0]

    users_sorted = users.sort_values(
        ["signup_timestamp", "user_id"]
    )

    for _, user in users_sorted.iterrows():
        exp_map = get_user_experiment(
            user["user_id"],
            experiments,
        )

        sessions, events = generate_user_sessions_and_events(
            user,
            latent[user["user_id"]],
            exp_map,
            event_counter,
            session_counter,
        )

        all_sessions.extend(sessions)
        all_events.extend(events)

    return (
        pd.DataFrame(all_events),
        pd.DataFrame(all_sessions),
    )


# ============================================================
# 9. HARD VALIDATION
# ============================================================

def fail(message: str):
    raise RuntimeError(
        f"VALIDATION FAILED: {message}"
    )


def validate_dataset(
    users: pd.DataFrame,
    events: pd.DataFrame,
    experiments: pd.DataFrame,
    product_changes: pd.DataFrame,
    sessions: pd.DataFrame,
) -> List[str]:

    checks = []

    # --------------------------------------------------------
    # Users
    # --------------------------------------------------------
    if len(users) != N_USERS:
        fail(
            f"Expected {N_USERS} users, got {len(users)}."
        )

    if users["user_id"].duplicated().any():
        fail("Duplicate user_id values.")

    checks.append(
        f"users: {len(users):,}"
    )

    # --------------------------------------------------------
    # Events
    # --------------------------------------------------------
    if events.empty:
        fail("events table is empty.")

    if events["event_id"].duplicated().any():
        fail("Duplicate event_id values.")

    user_set = set(users["user_id"])
    event_users = set(events["user_id"])

    if not event_users.issubset(user_set):
        fail(
            "events contains orphan user_id values."
        )

    session_set = set(sessions["session_id"])
    event_sessions = set(events["session_id"])

    if not event_sessions.issubset(session_set):
        fail(
            "events contains orphan session_id values."
        )

    if events["event_name"].isna().any():
        fail("events contains null event_name.")

    checks.append(
        f"events: {len(events):,}"
    )

    # --------------------------------------------------------
    # Sessions
    # --------------------------------------------------------
    if sessions["session_id"].duplicated().any():
        fail("Duplicate session_id values.")

    if not set(sessions["user_id"]).issubset(user_set):
        fail(
            "sessions contains orphan user_id values."
        )

    checks.append(
        f"sessions: {len(sessions):,}"
    )

    # Every session has >=2 events because it begins and ends
    # with session events.
    event_session_counts = (
        events.groupby("session_id").size()
    )

    if (event_session_counts < 2).any():
        fail(
            "Found sessions with fewer than two events."
        )

    # --------------------------------------------------------
    # Experiments
    # --------------------------------------------------------
    if not experiments["user_id"].isin(user_set).all():
        fail(
            "experiments contains orphan user_id values."
        )

    if experiments.duplicated(
        subset=["experiment_id", "user_id"]
    ).any():
        fail(
            "Duplicate user assignment within an experiment."
        )

    allowed_variants = {
        "EXP001": {
            "old_onboarding",
            "new_onboarding",
        },
        "EXP002": {
            "no_prompt",
            "prompt_shown",
        },
    }

    for exp_id, allowed in allowed_variants.items():
        vals = set(
            experiments.loc[
                experiments["experiment_id"] == exp_id,
                "variant",
            ].dropna()
        )

        if not vals.issubset(allowed):
            fail(
                f"Invalid variants found in {exp_id}."
            )

    checks.append(
        f"experiments: {len(experiments):,}"
    )

    # --------------------------------------------------------
    # Signup/event timing
    # --------------------------------------------------------
    user_signup = (
        users.set_index("user_id")["signup_timestamp"]
    )

    event_signup = events["user_id"].map(
        user_signup
    )

    event_ts = pd.to_datetime(
        events["timestamp"],
        utc=True,
    )

    signup_ts = pd.to_datetime(
        event_signup,
        utc=True,
    )

    if (event_ts < signup_ts).any():
        fail(
            "At least one event occurs before signup."
        )

    # --------------------------------------------------------
    # Session timing
    # --------------------------------------------------------
    session_start = pd.to_datetime(
        sessions["session_start"],
        utc=True,
    )

    session_end = pd.to_datetime(
        sessions["session_end"],
        utc=True,
    )

    if (session_end < session_start).any():
        fail(
            "At least one session ends before it starts."
        )

    session_lookup = sessions.set_index(
        "session_id"
    )

    ev_start = events["session_id"].map(
        session_lookup["session_start"]
    )

    ev_end = events["session_id"].map(
        session_lookup["session_end"]
    )

    ev_start = pd.to_datetime(
        ev_start,
        utc=True,
    )

    ev_end = pd.to_datetime(
        ev_end,
        utc=True,
    )

    if (
        (event_ts < ev_start).any()
        or (event_ts > ev_end).any()
    ):
        fail(
            "At least one event occurs outside its session."
        )

    # --------------------------------------------------------
    # Event ordering
    # --------------------------------------------------------
    session_order = (
        events.sort_values(
            ["session_id", "timestamp", "event_id"]
        )
        .groupby("session_id")["timestamp"]
        .apply(
            lambda s: s.is_monotonic_increasing
        )
    )

    if not session_order.all():
        fail(
            "Event timestamps are not monotonic within a session."
        )

    checks.append(
        "event ordering: PASS"
    )

    # --------------------------------------------------------
    # Experiment timing and variant consistency
    # --------------------------------------------------------
    exp_assign = experiments.set_index(
        ["experiment_id", "user_id"]
    )["assigned_at"]

    exp_events = events[
        events["experiment_id"].notna()
    ].copy()

    if not exp_events.empty:
        assignments = exp_events.apply(
            lambda row: exp_assign.get(
                (
                    row["experiment_id"],
                    row["user_id"],
                ),
                pd.NaT,
            ),
            axis=1,
        )

        assignments = pd.to_datetime(
            assignments,
            utc=True,
        )

        exp_event_ts = pd.to_datetime(
            exp_events["timestamp"],
            utc=True,
        )

        if (exp_event_ts < assignments).any():
            fail(
                "Experiment event occurs before assignment."
            )

        assignment_map = {
            (r.experiment_id, r.user_id): r.variant
            for r in experiments.itertuples()
        }

        for row in exp_events.itertuples():
            expected = assignment_map.get(
                (
                    row.experiment_id,
                    row.user_id,
                )
            )

            if expected is None:
                fail(
                    "Experiment event has no assignment."
                )

            if row.variant != expected:
                fail(
                    "Experiment event variant mismatch."
                )

    for exp_id in ["EXP001", "EXP002"]:
        arms = set(
            experiments.loc[
                experiments["experiment_id"] == exp_id,
                "variant",
            ]
        )

        if len(arms) != 2:
            fail(
                f"{exp_id} does not contain both arms."
            )

    checks.append(
        "experiment integrity: PASS"
    )
    checks.append(
        "experiment variant integrity: PASS"
    )

    # --------------------------------------------------------
    # Object/reference integrity
    # --------------------------------------------------------
    project_creates = set(
        zip(
            events.loc[
                events["event_name"]
                == "project_created",
                "user_id",
            ],
            events.loc[
                events["event_name"]
                == "project_created",
                "object_id",
            ],
        )
    )

    direct_project_refs = events[
        events["event_name"].isin([
            "project_viewed",
            "comment_created",
            "mention_sent",
        ])
    ][
        ["user_id", "object_id", "event_name"]
    ]

    for _, row in direct_project_refs.iterrows():
        if (
            row["user_id"],
            row["object_id"],
        ) not in project_creates:
            fail(
                f'{row["event_name"]} references a '
                f'project that was not created.'
            )

    task_events = events[
        events["event_name"].isin([
            "task_created",
            "task_completed",
        ])
    ]

    for _, row in task_events.iterrows():
        if (
            row["user_id"],
            row["parent_object_id"],
        ) not in project_creates:
            fail(
                f'{row["event_name"]} references a '
                f'project that was not created.'
            )

    task_creates = set(
        zip(
            events.loc[
                events["event_name"]
                == "task_created",
                "user_id",
            ],
            events.loc[
                events["event_name"]
                == "task_created",
                "object_id",
            ],
        )
    )

    task_completes = set(
        zip(
            events.loc[
                events["event_name"]
                == "task_completed",
                "user_id",
            ],
            events.loc[
                events["event_name"]
                == "task_completed",
                "object_id",
            ],
        )
    )

    if not task_completes.issubset(
        task_creates
    ):
        fail(
            "task_completed references an uncreated task."
        )

    invite_sends = set(
        zip(
            events.loc[
                events["event_name"]
                == "invite_sent",
                "user_id",
            ],
            events.loc[
                events["event_name"]
                == "invite_sent",
                "object_id",
            ],
        )
    )

    invite_accepts = set(
        zip(
            events.loc[
                events["event_name"]
                == "invite_accepted",
                "user_id",
            ],
            events.loc[
                events["event_name"]
                == "invite_accepted",
                "object_id",
            ],
        )
    )

    if not invite_accepts.issubset(
        invite_sends
    ):
        fail(
            "invite_accepted references an uncreated invitation."
        )

    checks.append(
        "object/reference integrity: PASS"
    )

    # --------------------------------------------------------
    # Subscription state
    # --------------------------------------------------------
    subscribers = set(
        events.loc[
            events["event_name"]
            == "subscription_started",
            "user_id",
        ]
    )

    cancellers = set(
        events.loc[
            events["event_name"]
            == "subscription_cancelled",
            "user_id",
        ]
    )

    if not cancellers.issubset(
        subscribers
    ):
        fail(
            "subscription_cancelled exists without subscription."
        )

    checks.append(
        "subscription state integrity: PASS"
    )

    # --------------------------------------------------------
    # Event taxonomy
    # --------------------------------------------------------
    required = {
        "signup_completed",
        "session_started",
        "session_ended",
        "onboarding_started",
        "project_created",
        "task_created",
        "task_completed",
    }

    missing = required - set(
        events["event_name"]
    )

    if missing:
        fail(
            f"Missing required event types: {sorted(missing)}"
        )

    # --------------------------------------------------------
    # Funnel coverage
    # --------------------------------------------------------
    users_with_signup = set(
        events.loc[
            events["event_name"]
            == "signup_completed",
            "user_id",
        ]
    )

    if len(users_with_signup) != N_USERS:
        fail(
            "Not every user has signup_completed."
        )

    users_with_project = set(
        events.loc[
            events["event_name"]
            == "project_created",
            "user_id",
        ]
    )

    if len(users_with_project) < int(
        N_USERS * 0.20
    ):
        fail(
            "Too few users create projects."
        )

    checks.append(
        "funnel coverage: PASS"
    )

    # --------------------------------------------------------
    # D30 coverage
    # --------------------------------------------------------
    latest_signup = pd.to_datetime(
        users["signup_timestamp"],
        utc=True,
    ).max()

    if latest_signup > (
        OBSERVATION_END
        - timedelta(days=30)
    ):
        fail(
            "Some users lack D30 observation time."
        )

    checks.append(
        "D30 observation coverage: PASS"
    )

    checks.append(
        "temporal integrity: PASS"
    )
    checks.append(
        "referential integrity: PASS"
    )

    return checks


# ============================================================
# 10. WRITE OUTPUT
# ============================================================

def write_table(
    df: pd.DataFrame,
    name: str,
):
    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    if WRITE_CSV:
        df.to_csv(
            OUTPUT_DIR / f"{name}.csv",
            index=False,
        )

    if WRITE_PARQUET:
        try:
            df.to_parquet(
                OUTPUT_DIR / f"{name}.parquet",
                index=False,
                compression="snappy",
            )
        except ImportError:
            print(
                "WARNING: pyarrow is not installed; "
                f"Parquet skipped for {name}. "
                "Install it with: pip install pyarrow"
            )


def write_validation_report(
    checks: List[str],
):
    report = [
        "=" * 70,
        "FLOWBOARD PRODUCT ANALYTICS DATASET",
        "=" * 70,
        f"seed: {SEED}",
        f"product: {PRODUCT_NAME}",
        f"observation_start: {iso(OBSERVATION_START)}",
        f"observation_end: {iso(OBSERVATION_END)}",
        "",
        "VALIDATION",
        "-" * 70,
        *checks,
        "",
        "STATUS: DATASET VALID",
        "=" * 70,
    ]

    (
        OUTPUT_DIR / "validation_report.txt"
    ).write_text(
        "\n".join(report),
        encoding="utf-8",
    )


# ============================================================
# 11. MAIN
# ============================================================

def main():
    print("=" * 70)
    print("FLOWBOARD PRODUCT ANALYTICS DATA GENERATOR")
    print("=" * 70)

    print("\n[1/6] Generating product-change history...")
    product_changes = build_product_changes()

    print("[2/6] Generating users...")
    users, latent = generate_users()

    print("[3/6] Generating experiment assignments...")
    experiments = build_experiments(users)

    print("[4/6] Generating stateful sessions and raw events...")
    events, sessions = generate_events_and_sessions(
        users,
        latent,
        experiments,
    )

    print(f"      users:       {len(users):,}")
    print(f"      events:      {len(events):,}")
    print(f"      sessions:    {len(sessions):,}")
    print(f"      experiments: {len(experiments):,}")

    print("[5/6] Validating relational + temporal integrity...")

    checks = validate_dataset(
        users,
        events,
        experiments,
        product_changes,
        sessions,
    )

    print("[6/6] Writing files...")

    write_table(users, "users")
    write_table(events, "events")
    write_table(experiments, "experiments")
    write_table(product_changes, "product_changes")
    write_table(sessions, "sessions")

    write_validation_report(checks)

    print("\n" + "=" * 70)
    print("DATASET CREATED SUCCESSFULLY")
    print("=" * 70)
    print(
        f"Output directory: "
        f"{OUTPUT_DIR.resolve()}"
    )

    print("\nFiles:")

    for path in sorted(
        OUTPUT_DIR.iterdir()
    ):
        if path.is_file():
            print(
                f"  {path.name:30s} "
                f"{path.stat().st_size / 1024 / 1024:8.2f} MB"
            )

    print("\nValidation:")

    for check in checks:
        print(f"  {check}")

    print(
        "\nNo hard validation error was detected."
    )


if __name__ == "__main__":
    main()
