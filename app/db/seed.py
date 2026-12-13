import asyncio
from datetime import time
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    ValidationError,
    model_validator,
)
from sqlalchemy import and_, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Branch, Master, MasterService, Schedule, Service, Setting
from app.db.session import async_session

SEED_FILE = Path(__file__).resolve().parents[2] / "data" / "seed.yaml"


class SeedRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BranchSeed(SeedRecord):
    name: str = Field(min_length=1)
    address: str = Field(min_length=1)
    work_hours_text: str = Field(min_length=1)
    parking_text: str | None = None
    google_url: str | None = None
    apple_url: str | None = None
    waze_url: str | None = None
    admin_telegram_id: int | None = None


class ServiceSeed(SeedRecord):
    category: str = Field(min_length=1)
    name_uk: str = Field(min_length=1)
    name_en: str = Field(min_length=1)
    price: StrictInt = Field(gt=0)
    duration_min: StrictInt = Field(gt=0)


class MasterSeed(SeedRecord):
    name: str = Field(min_length=1)
    specialization: str = Field(min_length=1)
    branch: str = Field(min_length=1)
    services: list[str] = Field(min_length=1)


class ScheduleSeed(SeedRecord):
    weekdays: list[Annotated[StrictInt, Field(ge=0, le=6)]] = Field(min_length=1)
    start_time: time
    end_time: time
    break_start: time
    break_end: time


class SeedData(SeedRecord):
    branches: list[BranchSeed] = Field(min_length=1)
    services: list[ServiceSeed] = Field(min_length=1)
    masters: list[MasterSeed] = Field(min_length=1)
    schedule: ScheduleSeed

    @model_validator(mode="after")
    def validate_catalog(self) -> "SeedData":
        branch_names = [branch.name for branch in self.branches]
        service_names = [service.name_uk for service in self.services]
        master_keys = [(master.name, master.branch) for master in self.masters]
        if len(set(branch_names)) != len(branch_names):
            raise ValueError("branch names must be unique")
        if len(set(service_names)) != len(service_names):
            raise ValueError("service name_uk values must be unique")
        if len(set(master_keys)) != len(master_keys):
            raise ValueError("master name and branch pairs must be unique")

        known_branches = set(branch_names)
        known_services = set(service_names)
        for master in self.masters:
            if master.branch not in known_branches:
                raise ValueError(f"unknown branch {master.branch!r} for master {master.name!r}")
            if len(set(master.services)) != len(master.services):
                raise ValueError(f"duplicate services for master {master.name!r}")
            unknown_services = set(master.services) - known_services
            if unknown_services:
                raise ValueError(
                    f"unknown services for master {master.name!r}: {sorted(unknown_services)}"
                )

        if len(set(self.schedule.weekdays)) != len(self.schedule.weekdays):
            raise ValueError("schedule weekdays must be unique")
        if self.schedule.start_time >= self.schedule.end_time:
            raise ValueError("schedule start_time must be before end_time")
        if not (
            self.schedule.start_time
            <= self.schedule.break_start
            < self.schedule.break_end
            <= self.schedule.end_time
        ):
            raise ValueError("schedule break must be inside working hours")
        return self


def load_seed_data(path: Path = SEED_FILE) -> SeedData:
    try:
        raw_data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return SeedData.model_validate(raw_data)
    except (OSError, yaml.YAMLError, ValidationError, ValueError) as exc:
        raise ValueError(f"Invalid seed data in {path}: {exc}") from exc


async def seed_branches(
    session: AsyncSession, data: SeedData
) -> dict[str, Branch]:
    names = [branch.name for branch in data.branches]
    result = await session.scalars(select(Branch).where(Branch.name.in_(names)))
    branches_by_name = {branch.name: branch for branch in result}

    new_branches = [
        Branch(
            name=branch.name,
            address=branch.address,
            work_hours_text=branch.work_hours_text,
            parking_text=branch.parking_text,
            google_url=branch.google_url,
            apple_url=branch.apple_url,
            waze_url=branch.waze_url,
            admin_telegram_id=branch.admin_telegram_id,
        )
        for branch in data.branches
        if branch.name not in branches_by_name
    ]
    session.add_all(new_branches)
    await session.flush()
    branches_by_name.update({branch.name: branch for branch in new_branches})
    return branches_by_name


async def seed_services(
    session: AsyncSession, data: SeedData
) -> dict[str, Service]:
    names = [service.name_uk for service in data.services]
    result = await session.scalars(select(Service).where(Service.name_uk.in_(names)))
    services_by_name = {service.name_uk: service for service in result}

    new_services = [
        Service(
            category=service.category,
            name_uk=service.name_uk,
            name_en=service.name_en,
            price=service.price,
            duration_min=service.duration_min,
        )
        for service in data.services
        if service.name_uk not in services_by_name
    ]
    session.add_all(new_services)
    await session.flush()
    services_by_name.update({service.name_uk: service for service in new_services})
    return services_by_name


async def seed_masters(
    session: AsyncSession, data: SeedData, branches_by_name: dict[str, Branch]
) -> dict[tuple[str, int], Master]:
    keys = [
        (master.name, branches_by_name[master.branch].id)
        for master in data.masters
    ]
    conditions = [
        and_(Master.name == name, Master.branch_id == branch_id)
        for name, branch_id in keys
    ]
    result = await session.scalars(select(Master).where(or_(*conditions)))
    masters_by_key = {(master.name, master.branch_id): master for master in result}

    new_masters = [
        Master(
            name=master.name,
            specialization=master.specialization,
            branch_id=branches_by_name[master.branch].id,
        )
        for master in data.masters
        if (master.name, branches_by_name[master.branch].id) not in masters_by_key
    ]
    session.add_all(new_masters)
    await session.flush()
    masters_by_key.update(
        {(master.name, master.branch_id): master for master in new_masters}
    )
    return masters_by_key


async def seed_master_services(
    session: AsyncSession,
    data: SeedData,
    masters_by_key: dict[tuple[str, int], Master],
    branches_by_name: dict[str, Branch],
    services_by_name: dict[str, Service],
) -> None:
    pairs = []
    for master_data in data.masters:
        master = masters_by_key[
            (master_data.name, branches_by_name[master_data.branch].id)
        ]
        for service_name in master_data.services:
            service = services_by_name[service_name]
            pairs.append((master.id, service.id))

    existing_result = await session.execute(
        select(MasterService.master_id, MasterService.service_id).where(
            tuple_(MasterService.master_id, MasterService.service_id).in_(pairs)
        )
    )
    existing_pairs = {
        (master_id, service_id) for master_id, service_id in existing_result
    }
    session.add_all(
        [
            MasterService(master_id=master_id, service_id=service_id)
            for master_id, service_id in pairs
            if (master_id, service_id) not in existing_pairs
        ]
    )


async def seed_schedules(
    session: AsyncSession,
    data: SeedData,
    masters_by_key: dict[tuple[str, int], Master],
    branches_by_name: dict[str, Branch],
) -> None:
    master_ids = [master.id for master in masters_by_key.values()]
    result = await session.scalars(
        select(Schedule).where(
            Schedule.master_id.in_(master_ids),
            Schedule.weekday.in_(data.schedule.weekdays),
        )
    )
    schedules_by_key = {
        (schedule.master_id, schedule.weekday): schedule for schedule in result
    }

    new_schedules = []
    for master_data in data.masters:
        master = masters_by_key[
            (master_data.name, branches_by_name[master_data.branch].id)
        ]
        for weekday in data.schedule.weekdays:
            key = (master.id, weekday)
            if key in schedules_by_key:
                schedule = schedules_by_key[key]
                schedule.start_time = data.schedule.start_time
                schedule.end_time = data.schedule.end_time
                schedule.break_start = data.schedule.break_start
                schedule.break_end = data.schedule.break_end
                continue
            new_schedules.append(
                Schedule(
                    master_id=master.id,
                    weekday=weekday,
                    start_time=data.schedule.start_time,
                    end_time=data.schedule.end_time,
                    break_start=data.schedule.break_start,
                    break_end=data.schedule.break_end,
                )
            )
    session.add_all(new_schedules)


async def main() -> None:
    data = load_seed_data()
    async with async_session() as session:
        branches_by_name = await seed_branches(session, data)
        services_by_name = await seed_services(session, data)
        masters_by_key = await seed_masters(session, data, branches_by_name)
        await seed_master_services(
            session, data, masters_by_key, branches_by_name, services_by_name
        )
        await seed_schedules(session, data, masters_by_key, branches_by_name)
        setting = await session.get(Setting, "cancel_window_hours")
        if setting is None:
            session.add(Setting(key="cancel_window_hours", value="2"))
        for key, value in (("hot_windows_enabled", "false"), ("hot_window_discount_percent", "10"), ("review_delay_min", "90"), ("cashback_percent", "5"), ("referral_bonus", "100")):
            setting = await session.get(Setting, key)
            if setting is None:
                session.add(Setting(key=key, value=value))
        await session.commit()


if __name__ == "__main__":
    asyncio.run(main())