"""Tests de la ligne de commande de clips.py."""

from __future__ import annotations

from clips import build_parser


def test_repartir_est_desactive_par_defaut() -> None:
    args = build_parser().parse_args(["vod.mp4"])

    assert args.repartir is False


def test_option_repartir_active_la_repartition() -> None:
    args = build_parser().parse_args(["vod.mp4", "--repartir"])

    assert args.repartir is True


def test_filtrer_souffle_est_desactive_par_defaut() -> None:
    args = build_parser().parse_args(["vod.mp4"])

    assert args.filtrer_souffle is False


def test_option_filtrer_souffle_active_le_filtre() -> None:
    args = build_parser().parse_args(["vod.mp4", "--filtrer-souffle"])

    assert args.filtrer_souffle is True
