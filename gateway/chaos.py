import time
import asyncio
import random
import logging
from typing import Dict, List, Optional
from gateway.schemas import ChaosFaultConfig

logger = logging.getLogger("shopsplain.chaos")


class ChaosSimulationError(Exception):
    """Exception raised when chaos simulation intentionally fails a provider."""
    def __init__(self, provider: str, error_code: int, message: str):
        self.provider = provider
        self.error_code = error_code
        super().__init__(f"[CHAOS-INJECTED] Provider '{provider}' failed with HTTP {error_code}: {message}")


class ChaosEngine:
    """
    Chaos testing engine for resilience validation.
    Injects synthetic delays, HTTP errors, 429 rate limits,
    and circuit trips into LLM provider pipelines.
    """

    def __init__(self):
        self.faults: Dict[str, ChaosFaultConfig] = {}

    def inject_fault(self, fault: ChaosFaultConfig):
        key = fault.provider or "all"
        self.faults[key] = fault
        logger.warning(f"Chaos fault injected for '{key}': {fault.fault_type} (p={fault.probability})")

    def clear_faults(self, provider: Optional[str] = None):
        if provider:
            self.faults.pop(provider, None)
            logger.info(f"Chaos fault cleared for '{provider}'.")
            return
        self.faults.clear()
        logger.info("All chaos faults cleared.")

    def get_active_faults(self) -> List[ChaosFaultConfig]:
        return [f for f in self.faults.values() if f.active]

    async def evaluate_and_apply(self, provider: str):
        """
        Evaluates if chaos should trigger for this provider.
        If triggered, sleeps or raises an exception.
        """
        fault = self.faults.get(provider) or self.faults.get("all")
        if not fault or not fault.active:
            return

        # Check probability
        if random.random() > fault.probability:
            return

        logger.info(f"Applying chaos fault '{fault.fault_type}' to provider '{provider}'")

        if fault.fault_type == "latency":
            delay = fault.latency_seconds or 2.0
            await asyncio.sleep(delay)

        elif fault.fault_type == "rate_limit":
            raise ChaosSimulationError(provider, 429, "Rate limit exceeded (Too Many Requests)")

        elif fault.fault_type == "timeout":
            await asyncio.sleep(fault.latency_seconds or 0.1)
            raise asyncio.TimeoutError(f"Simulated upstream timeout on {provider}")

        elif fault.fault_type == "error":
            code = fault.error_code or 500
            raise ChaosSimulationError(provider, code, f"Internal server error simulated on {provider}")

        elif fault.fault_type == "force_open":
            raise ChaosSimulationError(provider, 503, f"Simulated provider outage forcing open state on {provider}")


# Global singleton instance
chaos_engine = ChaosEngine()
