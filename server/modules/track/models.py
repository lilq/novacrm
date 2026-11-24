"""外勤轨迹 ORM（按日分区表 crm_location_track；DDL 见迁移 b3d7f2a9c5e）。

轨迹是高频追加的时序数据：不带逻辑删/治理五列全量（只留 data_class 等建表默认值），
ORM 只映射业务读写用到的列。"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, Numeric, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from infra.db import Base


class CrmLocationTrack(Base):
    __tablename__ = "crm_location_track"
    __table_args__ = {"postgresql_partition_by": "RANGE (track_date)"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    membership_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    track_date: Mapped[date] = mapped_column(Date, primary_key=True)
    lat: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    lng: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    accuracy_m: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=50)
    speed: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    source: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)  # 1 app_gps
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    gmt_create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    creator_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    creator_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
