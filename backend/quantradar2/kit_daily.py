"""Offline daily KiT-L inference on point-in-time OHLCV frames."""
import hashlib
import math
from pathlib import Path

import numpy as np
import pandas as pd


def file_digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class KitDailyPredictor:
    def __init__(self, checkpoint, stats_path, calendar_path, instruments_path):
        import json
        import torch
        from kit_v1.data.calendar import load_trading_days
        from kit_v1.data.normalize import load_stats
        from kit_v1.infer import load_model_and_config

        self.model, cfg = load_model_and_config(str(checkpoint), "large", 0)
        self.model.to("cuda").eval()
        self.context, self.horizon = cfg.data.window_for("1d")
        if (self.context, self.horizon) != (250, 20):
            raise ValueError("Unexpected daily checkpoint window")
        self.clip = cfg.data.soft_clip_c
        self.half_life = cfg.data.vol_ema_half_life_days
        self.stats = load_stats(stats_path)
        self.calendar = load_trading_days(calendar_path)
        self.instruments = json.loads(Path(instruments_path).read_text(encoding="utf-8"))
        self.device = torch.device("cuda")

    def forecast(self, symbol, history, seed, paths=10):
        import torch
        from kit_v1.infer import (prepare_inference_window, flow_sample,
                                  denormalize_paths, paths_to_ohlcv)

        keep = self.context + math.ceil(12 * self.half_life) + 8
        frame = history.tail(keep).copy()
        frame["datetime"] = pd.to_datetime(frame.date) + pd.Timedelta(hours=15)
        inst = self.instruments.get(symbol, {})
        window = prepare_inference_window(
            frame, "ashare", "1d", self.context, self.horizon, self.stats,
            soft_clip_c=self.clip, half_life_days=self.half_life,
            sector_id=int(inst.get("sector", 0)), inst_id=int(inst.get("vocab_index", 0)),
            trading_days=self.calendar)
        if window["n_pad"] or self.calendar is None or window["future_timestamps"][-1].date() > pd.Timestamp(self.calendar[-1]).date():
            raise ValueError("Incomplete history or exchange calendar")
        with torch.inference_mode():
            draws = flow_sample(
                self.model, window["x_ctx"], window["cond"], Lh=self.horizon, steps=32,
                solver="euler", n_paths=paths, generator=torch.Generator().manual_seed(seed),
                device=self.device, precision="bf16", chunk_size=paths)
        features = denormalize_paths(draws, "ashare", "1d", self.stats, c=self.clip)[0]
        prices = paths_to_ohlcv(features, window["prev_close"], window["prev_ema"],
                                window["half_life_bars"])["close"][:, :5]
        if not np.isfinite(prices).all() or np.any(prices <= 0):
            raise ValueError("Invalid KiT price paths")
        return pd.DataFrame(dict(horizon=range(1, 6), predicted_close=prices.mean(axis=0),
                                 target_date=window["future_timestamps"][:5].strftime("%Y-%m-%d")))
