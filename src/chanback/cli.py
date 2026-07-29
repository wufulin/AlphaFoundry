from __future__ import annotations

from pathlib import Path

import typer
import yaml

from chanback.data.providers import AlpacaProvider, CsvProvider, PolygonProvider
from chanback.backtrader_bollinger.config import load_bollinger_config
from chanback.backtrader_bollinger.approved_factor_development import (
    build_development_manifest,
    complete_development_experiment,
    fail_development_experiment,
    fetch_development_bars,
    read_development_parquet,
    register_development_experiment,
    run_development_experiment,
    write_development_outputs,
)
from chanback.backtrader_bollinger.data import load_or_fetch_bars, prepare_backtrader_bars
from chanback.backtrader_bollinger.governed_experiment import run_governed_factor_research_pipeline
from chanback.backtrader_bollinger.governance import (
    build_experiment_manifest,
    complete_experiment,
    fail_experiment,
    register_experiment,
)
from chanback.backtrader_bollinger.hypothesis_discovery import (
    build_discovery_context,
    build_hypothesis_batch,
    load_json_object,
    register_hypothesis_batch,
    write_batch_outputs,
    write_preparation_outputs,
    write_reflection_outputs,
)
from chanback.backtrader_bollinger.factor_preregistration import (
    build_preregistration_manifest,
    register_preregistration,
    write_preregistration_outputs,
)
from chanback.backtrader_bollinger.report import write_factor_outputs, write_research_outputs
from chanback.backtrader_bollinger.runner import run_research_pipeline
from chanback.pipeline import run_daily_pipeline, run_pipeline

app = typer.Typer(no_args_is_help=True)


def _make_provider(provider: str, input_path: Path | None):
    if provider == "csv":
        if input_path is None:
            raise typer.BadParameter("csv provider requires --input")
        return CsvProvider(input_path)
    if provider == "alpaca":
        import os

        key_id = os.environ.get("APCA_API_KEY_ID")
        secret = os.environ.get("APCA_API_SECRET_KEY")
        if not key_id or not secret:
            raise typer.BadParameter(
                "Alpaca 凭证缺失：export APCA_API_KEY_ID / APCA_API_SECRET_KEY（见 docs §F4）"
            )
        return AlpacaProvider(key_id, secret)
    if provider == "polygon":
        import os

        return PolygonProvider(os.environ["POLYGON_API_KEY"])
    raise typer.BadParameter(f"unknown provider: {provider}")


@app.command("fetch-data")
def fetch_data(
    provider: str = typer.Option(...),
    symbol: str = typer.Option(...),
    start: str | None = typer.Option(None),
    end: str | None = typer.Option(None),
    out: Path = typer.Option(...),
    input_path: Path | None = typer.Option(None, "--input", "--input-path"),
) -> None:
    p = _make_provider(provider, input_path)
    df = p.fetch_bars(symbol, start, end)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out)
    typer.echo(f"wrote {out} ({len(df)} bars)")


@app.command("run-backtest")
def run_backtest_cmd(
    input_path: Path = typer.Option(..., "--input", "--input-path"),
    symbol: str = typer.Option("TSLA"),
    out: Path = typer.Option(...),
    config_path: Path = typer.Option(Path("configs/tsla_chanlun.yml"), "--config"),
) -> None:
    config = yaml.safe_load(config_path.read_text())
    initial_cash = float(config["portfolio"]["initial_cash"])
    result = run_pipeline(input_path, out, symbol, initial_cash, config)
    typer.echo(f"wrote {result.output_dir} ({result.trade_count} trades)")


@app.command("run-daily-backtest")
def run_daily_backtest_cmd(
    input_path: Path = typer.Option(..., "--input", "--input-path"),
    symbol: str = typer.Option("TSLA"),
    out: Path = typer.Option(...),
    config_path: Path = typer.Option(Path("configs/tsla_daily.yml"), "--config"),
) -> None:
    config = yaml.safe_load(config_path.read_text())
    initial_cash = float(config["portfolio"]["initial_cash"])
    result = run_daily_pipeline(input_path, out, symbol, initial_cash, config)
    typer.echo(f"wrote {result.output_dir} ({result.trade_count} trades)")


@app.command("run-backtrader-bollinger")
def run_backtrader_bollinger_cmd(
    input_path: Path | None = typer.Option(None, "--input", "--input-path"),
    symbol: str = typer.Option("TSLA"),
    start: str | None = typer.Option(None),
    end: str | None = typer.Option(None),
    provider: str = typer.Option("alpaca"),
    cache_path: Path | None = typer.Option(None, "--cache", "--cache-path"),
    out: Path = typer.Option(Path("outputs/tsla_backtrader_bollinger")),
    config_path: Path = typer.Option(Path("configs/tsla_backtrader_bollinger.yml"), "--config"),
) -> None:
    config = load_bollinger_config(config_path)
    data_config = config.data
    if provider != data_config.provider:
        data_config = type(data_config)(
            provider=provider,
            input_timeframe=data_config.input_timeframe,
            target_timeframe=data_config.target_timeframe,
            rth_only=data_config.rth_only,
            adjustment=data_config.adjustment,
            extended_hours=data_config.extended_hours,
        )
    raw_bars, metadata = load_or_fetch_bars(input_path, cache_path, symbol, start, end, data_config)
    bars, data_quality = prepare_backtrader_bars(raw_bars, symbol, data_config)
    payload = run_research_pipeline(bars, config, metadata, data_quality)
    write_research_outputs(payload, out)
    best_id = payload["best_params"].get("params_id", "")
    typer.echo(f"wrote {out} best={best_id} test_sharpe={payload.get('test_sharpe', '')}")


@app.command("run-backtrader-bollinger-factors")
def run_backtrader_bollinger_factors_cmd(
    input_path: Path | None = typer.Option(None, "--input", "--input-path"),
    symbol: str = typer.Option("TSLA"),
    start: str | None = typer.Option(None),
    end: str | None = typer.Option(None),
    provider: str = typer.Option("alpaca"),
    cache_path: Path | None = typer.Option(None, "--cache", "--cache-path"),
    out: Path = typer.Option(Path("outputs/tsla_backtrader_bollinger_factors")),
    config_path: Path = typer.Option(Path("configs/tsla_backtrader_bollinger.yml"), "--config"),
    ledger_path: Path = typer.Option(
        Path("outputs/research_ledger/backtrader_bollinger_factors.jsonl"),
        "--ledger",
    ),
) -> None:
    config = load_bollinger_config(config_path)
    data_config = config.data
    if provider != data_config.provider:
        data_config = type(data_config)(
            provider=provider,
            input_timeframe=data_config.input_timeframe,
            target_timeframe=data_config.target_timeframe,
            rth_only=data_config.rth_only,
            adjustment=data_config.adjustment,
            extended_hours=data_config.extended_hours,
        )
    raw_bars, metadata = load_or_fetch_bars(input_path, cache_path, symbol, start, end, data_config)
    bars, data_quality = prepare_backtrader_bars(raw_bars, symbol, data_config)
    manifest = build_experiment_manifest(bars, config)
    registration = register_experiment(ledger_path, manifest)
    try:
        payload = run_governed_factor_research_pipeline(
            bars, config, metadata, data_quality, manifest
        )
        completion = complete_experiment(
            ledger_path, manifest, payload["best_factor_profile"]
        )
    except Exception as exc:
        fail_experiment(ledger_path, manifest, type(exc).__name__)
        raise
    payload["ledger_event"] = {
        "ledger_path": str(ledger_path),
        "registration": registration,
        "completion": completion,
    }
    write_factor_outputs(payload, out)
    profile = payload["best_factor_profile"]
    typer.echo(
        f"wrote {out} experiment={manifest['experiment_id']} "
        f"registration={registration['registration_type']} "
        f"selected={profile.get('selected_profile', '')} "
        f"rank_winner={profile.get('rank_winner', '')} "
        f"promoted={profile.get('promoted', False)}"
    )


@app.command("prepare-backtrader-factor-discovery")
def prepare_backtrader_factor_discovery_cmd(
    out: Path = typer.Option(
        Path("outputs/tsla_factor_hypothesis_discovery/preparation")
    ),
) -> None:
    context = build_discovery_context()
    write_preparation_outputs(out)
    typer.echo(
        f"wrote {out} context={context['context_fingerprint']} "
        "backtest_authorized=False"
    )


@app.command("prepare-backtrader-factor-reflection")
def prepare_backtrader_factor_reflection_cmd(
    proposal_path: Path = typer.Option(..., "--proposal"),
    out: Path = typer.Option(
        Path("outputs/tsla_factor_hypothesis_discovery/reflection")
    ),
) -> None:
    context = build_discovery_context()
    proposal = load_json_object(proposal_path)
    write_reflection_outputs(proposal, out)
    typer.echo(
        f"wrote {out} context={context['context_fingerprint']} "
        "backtest_authorized=False"
    )


@app.command("register-backtrader-factor-discovery")
def register_backtrader_factor_discovery_cmd(
    proposal_path: Path = typer.Option(..., "--proposal"),
    reflection_path: Path = typer.Option(..., "--reflection"),
    out: Path = typer.Option(
        Path("outputs/tsla_factor_hypothesis_discovery/registered")
    ),
) -> None:
    proposal = load_json_object(proposal_path)
    reflection = load_json_object(reflection_path)
    batch = build_hypothesis_batch(proposal, reflection)
    registration = register_hypothesis_batch(batch)
    write_batch_outputs(
        proposal,
        reflection,
        batch,
        registration,
        out,
    )
    typer.echo(
        f"wrote {out} batch={batch['batch_id']} "
        f"registration={registration['registration_type']} "
        f"final_cards={len(batch['final_cards'])} "
        "backtest_authorized=False"
    )


@app.command("preregister-backtrader-approved-factors")
def preregister_backtrader_approved_factors_cmd(
    out: Path = typer.Option(
        Path("outputs/tsla_approved_factor_preregistration_stage5")
    ),
) -> None:
    manifest = build_preregistration_manifest()
    registration = register_preregistration(manifest)
    write_preregistration_outputs(out, manifest, registration)
    typer.echo(
        f"wrote {out} preregistration={manifest['preregistration_id']} "
        f"registration={registration['registration_type']} "
        f"candidates={len(manifest['candidate_family'])} "
        "backtest_authorized=False"
    )


@app.command("fetch-backtrader-approved-factor-development-data")
def fetch_backtrader_approved_factor_development_data_cmd(
    out: Path = typer.Option(
        Path(
            "outputs/tsla_approved_factor_development_stage6/"
            "TSLA_1d_development.parquet"
        )
    ),
) -> None:
    bars, metadata = fetch_development_bars(out)
    typer.echo(
        f"wrote {out} bars={len(bars)} "
        f"holdout_rows_loaded={metadata['holdout_rows_loaded']}"
    )


@app.command("run-backtrader-approved-factor-development")
def run_backtrader_approved_factor_development_cmd(
    input_path: Path = typer.Option(
        ...,
        "--input",
        "--input-path",
    ),
    out: Path = typer.Option(
        Path("outputs/tsla_approved_factor_development_stage6")
    ),
    config_path: Path = typer.Option(
        Path("configs/tsla_backtrader_bollinger.yml"),
        "--config",
    ),
) -> None:
    config = load_bollinger_config(config_path)
    bars, metadata = read_development_parquet(input_path)
    manifest = build_development_manifest(bars, config)
    registration = register_development_experiment(manifest)
    try:
        payload = run_development_experiment(
            bars,
            config,
            manifest,
        )
        completion = complete_development_experiment(
            manifest,
            payload["selected_candidate"],
        )
    except Exception as exc:
        fail_development_experiment(
            manifest,
            type(exc).__name__,
        )
        raise
    write_development_outputs(
        out,
        payload,
        metadata,
        registration,
        completion,
    )
    selected = payload["selected_candidate"]
    typer.echo(
        f"wrote {out} experiment={manifest['experiment_id']} "
        f"registration={registration['registration_type']} "
        f"selected={selected['selected_candidate']} "
        f"rank_winner={selected['rank_winner']} "
        f"promoted={selected['promoted']} "
        "holdout_accessed=False"
    )


if __name__ == "__main__":
    app()
