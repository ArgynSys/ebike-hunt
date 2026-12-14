"""Conservative per-site pacing with latency feedback and explicit cooldowns."""
from __future__ import annotations

import time


class AdaptivePacer:
    def __init__(self, min_delay: float = 5, max_delay: float = 15, target_latency: float = 6.0):
        self.min_delay = max(1.0, float(min_delay))
        self.max_delay = max(self.min_delay, float(max_delay))
        self.target_latency = max(1.0, float(target_latency))
        self.delay = (self.min_delay + self.max_delay) / 2
        self.latency_ewma: float | None = None
        self.integral = 0.0
        self.previous_error = 0.0
        self.cooldown_until = 0.0
        self.captcha_count = 0

    def observe(self, latency: float, *, captcha: bool = False, failed: bool = False) -> float:
        latency = max(0.0, float(latency))
        self.latency_ewma = latency if self.latency_ewma is None else 0.25 * latency + 0.75 * self.latency_ewma
        error = self.target_latency - self.latency_ewma
        self.integral = max(-20.0, min(20.0, self.integral + error))
        derivative = error - self.previous_error
        self.previous_error = error
        # Fast, clean responses gradually approach the configured minimum;
        # slow responses increase spacing through a bounded PID correction.
        correction = 0.45 * error + 0.035 * self.integral + 0.10 * derivative
        self.delay = max(self.min_delay, min(self.max_delay, self.delay - correction))
        if captcha or failed:
            self.captcha_count += int(captcha)
            multiplier = 2.0 if failed else 1.5
            self.delay = min(self.max_delay, max(self.delay, self.min_delay * multiplier))
            if captcha:
                self.cooldown_until = time.monotonic() + min(1800, 300 * self.captcha_count)
        elif self.captcha_count:
            self.captcha_count = max(0, self.captcha_count - 1)
        return self.delay

    @property
    def cooling_down(self) -> bool:
        return time.monotonic() < self.cooldown_until
