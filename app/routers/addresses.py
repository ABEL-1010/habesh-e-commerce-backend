"""Delivery address book. Orders freeze a copy at checkout, so editing or
deleting addresses here never rewrites order history."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.config import settings
from app.db import get_db
from app.db_models import Address
from app.schemas import AddressCreate, AddressOut, AddressUpdate

router = APIRouter(prefix=f"{settings.API_PREFIX}/me/addresses", tags=["addresses"])

MAX_ADDRESSES_PER_USER = 10


def _get_owned(db: Session, address_id: str, user_id: str) -> Address:
    address = db.get(Address, address_id)
    if address is None or address.user_id != user_id:
        raise HTTPException(404, "address not found")
    return address


def _clear_default(db: Session, user_id: str):
    db.execute(
        update(Address).where(Address.user_id == user_id).values(is_default=False)
    )


@router.post("", response_model=AddressOut, status_code=201)
def create_address(body: AddressCreate, user: CurrentUser, db: Session = Depends(get_db)):
    count = len(db.scalars(
        select(Address.id).where(Address.user_id == user["id"])
    ).all())
    if count >= MAX_ADDRESSES_PER_USER:
        raise HTTPException(409, f"address book is full ({MAX_ADDRESSES_PER_USER} max)")

    if body.is_default or count == 0:  # first address becomes the default
        _clear_default(db, user["id"])
        body.is_default = True

    address = Address(user_id=user["id"], **body.model_dump())
    db.add(address)
    db.commit()
    db.refresh(address)
    return address


@router.get("", response_model=list[AddressOut])
def list_addresses(user: CurrentUser, db: Session = Depends(get_db)):
    return db.scalars(
        select(Address)
        .where(Address.user_id == user["id"])
        .order_by(Address.is_default.desc(), Address.created_at.desc())
    ).all()


@router.patch("/{address_id}", response_model=AddressOut)
def update_address(
    address_id: str,
    body: AddressUpdate,
    user: CurrentUser,
    db: Session = Depends(get_db),
):
    address = _get_owned(db, address_id, user["id"])
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "no fields to update")
    if changes.get("is_default"):
        _clear_default(db, user["id"])
    for field, value in changes.items():
        setattr(address, field, value)
    db.commit()
    db.refresh(address)
    return address


@router.delete("/{address_id}", status_code=204)
def delete_address(address_id: str, user: CurrentUser, db: Session = Depends(get_db)):
    address = _get_owned(db, address_id, user["id"])
    db.delete(address)
    db.commit()
