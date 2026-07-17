"""Measurement profiles — saved, editable measurement sets per user.

Flow: the frontend calls the stateless POST /measure, shows the result in
editable fields, and when the user confirms it POSTs the (possibly
adjusted) values here. Manual/tailor-taken measurements use the same
endpoint with source="manual" | "tailor".

All endpoints require a Better Auth session; every query is scoped to the
signed-in user, so nobody can read or edit someone else's profiles.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.config import settings
from app.correction import recommend_size
from app.db import get_db
from app.db_models import MeasurementProfile
from app.schemas import (
    MeasurementProfileCreate,
    MeasurementProfileOut,
    MeasurementProfileUpdate,
)

router = APIRouter(
    prefix=f"{settings.API_PREFIX}/me/measurements",
    tags=["measurement profiles"],
)

MAX_PROFILES_PER_USER = 10


def _get_owned(db: Session, profile_id: str, user_id: str) -> MeasurementProfile:
    profile = db.get(MeasurementProfile, profile_id)
    # 404 (not 403) for other users' profiles: don't leak that the id exists.
    if profile is None or profile.user_id != user_id:
        raise HTTPException(404, "measurement profile not found")
    return profile


def _validate_height(height_cm: float):
    if not (settings.MIN_HEIGHT_CM <= height_cm <= settings.MAX_HEIGHT_CM):
        raise HTTPException(
            422,
            f"height_cm must be between {settings.MIN_HEIGHT_CM} and "
            f"{settings.MAX_HEIGHT_CM}.",
        )


def _refresh_size(profile: MeasurementProfile):
    profile.recommended_size = recommend_size(
        profile.bust_circumference,
        profile.waist_circumference,
        profile.hip_circumference,
    )["recommended_size"]


@router.post("", response_model=MeasurementProfileOut, status_code=201)
def create_profile(
    body: MeasurementProfileCreate,
    user: CurrentUser,
    db: Session = Depends(get_db),
):
    _validate_height(body.height_cm)

    count = len(db.scalars(
        select(MeasurementProfile.id).where(MeasurementProfile.user_id == user["id"])
    ).all())
    if count >= MAX_PROFILES_PER_USER:
        raise HTTPException(
            409, f"You already have {MAX_PROFILES_PER_USER} profiles — "
                 "delete one before adding another."
        )

    profile = MeasurementProfile(user_id=user["id"], **body.model_dump())
    _refresh_size(profile)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


@router.get("", response_model=list[MeasurementProfileOut])
def list_profiles(user: CurrentUser, db: Session = Depends(get_db)):
    return db.scalars(
        select(MeasurementProfile)
        .where(MeasurementProfile.user_id == user["id"])
        .order_by(MeasurementProfile.created_at.desc())
    ).all()


@router.get("/{profile_id}", response_model=MeasurementProfileOut)
def get_profile(profile_id: str, user: CurrentUser, db: Session = Depends(get_db)):
    return _get_owned(db, profile_id, user["id"])


@router.patch("/{profile_id}", response_model=MeasurementProfileOut)
def update_profile(
    profile_id: str,
    body: MeasurementProfileUpdate,
    user: CurrentUser,
    db: Session = Depends(get_db),
):
    profile = _get_owned(db, profile_id, user["id"])

    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "no fields to update")
    if "height_cm" in changes:
        _validate_height(changes["height_cm"])

    for field, value in changes.items():
        setattr(profile, field, value)

    # A hand-edited profile is no longer the model's output.
    if changes.keys() & {
        "bust_circumference", "waist_circumference", "hip_circumference",
        "shoulder_width", "arm_length", "dress_length_shoulder_to_ankle",
    }:
        profile.corrected = False
        if "source" not in changes:
            profile.source = "manual"
    _refresh_size(profile)

    db.commit()
    db.refresh(profile)
    return profile


@router.delete("/{profile_id}", status_code=204)
def delete_profile(profile_id: str, user: CurrentUser, db: Session = Depends(get_db)):
    profile = _get_owned(db, profile_id, user["id"])
    db.delete(profile)
    db.commit()
