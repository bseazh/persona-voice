"""Agent A CallTaskSpec compiler & first-round supplier seed list (M4)."""
from __future__ import annotations

from services.inquiry.schemas import CallTaskSpec, InquiryTaskSpec, SupplierRef

FIRST_ROUND_RENTAL_SUPPLIERS: list[SupplierRef] = [
    SupplierRef(
        supplier_id="sup_youyi",
        name="优易电脑租赁（深圳）有限公司",
        phone="0755-25518069",
        notes="有工作站租赁及内存定制说明。先问深圳现货、三块盘和四口网卡能否配齐。",
    ),
    SupplierRef(
        supplier_id="sup_lenovo_daas",
        name="联想商用服务 DaaS",
        phone="400-610-0909",
        notes="有 ThinkStation 经营性租赁。目录列有一年，问一台起租和半年特批。",
    ),
    SupplierRef(
        supplier_id="sup_edianyun",
        name="易点云",
        phone="400-810-9528",
        notes="有近似 4070 Super 挂牌机。问两档定制后的整机租金及库存。",
    ),
    SupplierRef(
        supplier_id="sup_xinanyun",
        name="深圳市信安云信息技术有限公司",
        phone="13543262833",
        notes="官网有 4090 本地部署服务器。优先确认能否提供单卡塔式工作站。",
    ),
]


def compile_call_tasks(
    inquiry: InquiryTaskSpec,
    suppliers: list[SupplierRef] | None = None,
) -> list[CallTaskSpec]:
    """Compile isolated CallTaskSpec objects obeying execution_limits.max_suppliers."""
    pool = suppliers if suppliers is not None else FIRST_ROUND_RENTAL_SUPPLIERS
    capped = pool[: inquiry.execution_limits.max_suppliers]
    return [
        CallTaskSpec.from_inquiry_task(
            inquiry,
            supplier=sup,
            call_task_id=f"{inquiry.task_id}__{sup.supplier_id}",
        )
        for sup in capped
    ]
