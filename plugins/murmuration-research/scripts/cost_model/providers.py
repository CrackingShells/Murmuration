"""Host-specific constants of the cache rule, one table entry per provider, each value with its source.

The price vector selects the entry: prices["provider"], default "anthropic". An unknown provider is an error, so a second host
adds an entry here and nothing else changes. The values are facts about the host's prompt cache, not model parameters.
"""

PROVIDERS = {
    "anthropic": {
        "tau_main": {"value": 3600.0, "source": "replay_refined.py rule 2 (agent-cost-theory@691002c): main sessions use the 1 h cache tier; the lab's tier file holds 639 main records, all 1 h"},
        "tau_sub": {"value": 300.0, "source": "replay_refined.py rule 2 (agent-cost-theory@691002c): subagents use the 5 min cache tier"},
        "warm_gap_s": {"value": 30.0, "source": "idle seconds between planned calls that keeps them warm (inside both tiers); an assumed planning gap, not a measurement"},
    },
}
DEFAULT = "anthropic"


def provider_of(prices=None):
    name = (prices or {}).get("provider", DEFAULT)
    if name not in PROVIDERS:
        raise ValueError("unknown provider %r; known: %s" % (name, ", ".join(sorted(PROVIDERS))))
    return name


def pconst(provider, key):
    if provider not in PROVIDERS:
        raise ValueError("unknown provider %r; known: %s" % (provider, ", ".join(sorted(PROVIDERS))))
    return PROVIDERS[provider][key]["value"]
