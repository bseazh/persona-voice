"""services/delivery：核验与交付（Phase 7，FR-017 搬目录）。

- ``verifier``：防幻觉终检（grounded_verifier）；
- ``compare``：比价与交付输出（rental_compare/feishu_writer）。

由 services/inquiry/verifier/ 与 services/inquiry/compare/ 原样迁入，
只改包路径，不改行为。
"""
