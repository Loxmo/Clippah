"""Tests de la ligne de commande de clips.py."""

from __future__ import annotations

from clips import build_parser


def test_repartir_est_desactive_par_defaut() -> None:
    args = build_parser().parse_args(["vod.mp4"])

    assert args.repartir is False


def test_option_repartir_active_la_repartition() -> None:
    args = build_parser().parse_args(["vod.mp4", "--repartir"])

    assert args.repartir is True
