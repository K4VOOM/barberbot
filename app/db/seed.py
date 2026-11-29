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
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Branch, Master, MasterService, Schedule, Service
from app.db.session import async_session

SEED_FILE = Path(__file__).resolve().parents[2] / "data" / "seed.yaml"


class SeedRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BranchSeed(SeedRecord):
    name: str = Field(min_length=1)
    address: str = Field(min_length=1)
    work_hours_text: str = Field(min_length=1)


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
    branches: list[BranchSeed]
    services: list[ServiceSeed]
    masters: list[MasterSeed]
    schedule: ScheduleSeed

    @model_validator(mode="after")
    def validate_catalog(self) -> "SeedData":
        if (len(self.branches), len(self.services), len(self.masters)) != (2, 8, 4):
            raise ValueError("seed must define exactly 2 branches, 8 services, and 4 masters")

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

        if (
            self.schedule.weekdays != [0, 1, 2, 3, 4, 5]
            or self.schedule.start_time != time(10, 0)
            or self.schedule.end_time != time(20, 0)
            or self.schedule.break_start != time(14, 0)
            or self.schedule.break_end != time(15, 0)
        ):
            raise ValueError("schedule must be Mon-Sat 10:00-20:00 with a 14:00-15:00 break")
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
) -> dict[tuple[str, str], Master]:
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
    masters_by_key: dict[tuple[str, str], Master],
    branches_by_name: dict[str, Branch],
    services_by_name: dict[str, Service],
) -> None:
    new_links = []
    for master_data in data.masters:
        master = masters_by_key[
            (master_data.name, branches_by_name[master_data.branch].id)
        ]
        for service_name in master_data.services:
            service = services_by_name[service_name]
            key = (master.id, service.id)
            if await session.get(MasterService, key) is None:
                new_links.append(MasterService(master_id=key[0], service_id=key[1]))
    session.add_all(new_links)


async def seed_schedules(
    session: AsyncSession,
    data: SeedData,
    masters_by_key: dict[tuple[str, str], Master],
    branches_by_name: dict[str, Branch],
) -> None:
    master_ids = [master.id for master in masters_by_key.values()]
    result = await session.scalars(
        select(Schedule).where(
            Schedule.master_id.in_(master_ids),
            Schedule.weekday.in_(data.schedule.weekdays),
        )
    )
    existing = {(schedule.master_id, schedule.weekday) for schedule in result}

    new_schedules = []
    for master_data in data.masters:
        master = masters_by_key[
            (master_data.name, branches_by_name[master_data.branch].id)
        ]
        for weekday in data.schedule.weekdays:
            if (master.id, weekday) in existing:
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
        await session.commit()


if __name__ == "__main__":
    asyncio.run(main())
