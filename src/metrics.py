"""
Metrics collection for MyRedis.
"""
import time
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)


class MetricsCollector:
    """
    Collects and exposes server metrics.
    """
    def __init__(self):
        self.start_time = time.time()
        self.total_commands = 0
        self.connected_clients = 0
        self.cache_hits = 0
        self.cache_misses = 0
        self._command_counter = 0
        self._last_second_commands = 0
        self._last_second_time = time.time()
        self._ops_per_sec = 0
        # Track per-command stats
        self._command_stats: Dict[bytes, int] = {}

        # Memory (set by the INFO command from the eviction policy)
        self.used_memory = 0
        self.used_memory_human = "0B"

        # Keyspace info (populated by storage)
        self.keys = 0
        self.expires = 0
        self.avg_ttl = 0

    def record_command(self, command_name: bytes) -> None:
        """Record a command execution."""
        self.total_commands += 1
        self._command_counter += 1

        # Track per-command stats
        cmd = command_name.upper()
        self._command_stats[cmd] = self._command_stats.get(cmd, 0) + 1

        # Compute instantaneous ops/sec
        now = time.time()
        if now - self._last_second_time >= 1.0:
            self._ops_per_sec = self._command_counter
            self._command_counter = 0
            self._last_second_time = now

    def record_hit(self) -> None:
        """Record a cache hit (successful GET)."""
        self.cache_hits += 1

    def record_miss(self) -> None:
        """Record a cache miss (failed GET)."""
        self.cache_misses += 1

    def client_connected(self) -> None:
        """Increment connected clients count."""
        self.connected_clients += 1

    def client_disconnected(self) -> None:
        """Decrement connected clients count."""
        self.connected_clients -= 1
        if self.connected_clients < 0:
            self.connected_clients = 0

    def get_info(self) -> Dict[str, Any]:
        """Return all metrics as a dictionary."""
        uptime = int(time.time() - self.start_time)
        total_ops = self.total_commands
        ops_per_sec = self._ops_per_sec

        # Hit ratio
        total_gets = self.cache_hits + self.cache_misses
        hit_ratio = 0.0
        if total_gets > 0:
            hit_ratio = self.cache_hits / total_gets * 100

        return {
            # Server
            "redis_version": "7.0.15 (MyRedis)",
            "uptime_in_seconds": uptime,
            "uptime_in_days": uptime // 86400,

            # Clients
            "connected_clients": self.connected_clients,

            # Memory (will be filled by eviction policy)
            "used_memory": self.used_memory,
            "used_memory_human": self.used_memory_human,

            # Stats
            "total_commands_processed": total_ops,
            "instantaneous_ops_per_sec": ops_per_sec,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "cache_hit_ratio": round(hit_ratio, 2),

            # Keyspace
            "db0_keys": self.keys,
            "db0_expires": self.expires,
            "db0_avg_ttl": self.avg_ttl,

            # Per-command stats
            "command_stats": self._command_stats,
        }

    def get_info_string(self) -> str:
        """Return metrics as a multi-line string (Redis INFO format)."""
        info = self.get_info()
        lines = []

        lines.append("# Server")
        lines.append(f"redis_version:{info['redis_version']}")
        lines.append(f"uptime_in_seconds:{info['uptime_in_seconds']}")
        lines.append(f"uptime_in_days:{info['uptime_in_days']}")

        lines.append("# Clients")
        lines.append(f"connected_clients:{info['connected_clients']}")

        lines.append("# Memory")
        lines.append(f"used_memory:{info['used_memory']}")
        lines.append(f"used_memory_human:{info['used_memory_human']}")

        lines.append("# Stats")
        lines.append(f"total_commands_processed:{info['total_commands_processed']}")
        lines.append(f"instantaneous_ops_per_sec:{info['instantaneous_ops_per_sec']}")
        lines.append(f"cache_hits:{info['cache_hits']}")
        lines.append(f"cache_misses:{info['cache_misses']}")
        lines.append(f"cache_hit_ratio:{info['cache_hit_ratio']}%")

        lines.append("# Keyspace")
        lines.append(f"db0:keys={info['db0_keys']},expires={info['db0_expires']},avg_ttl={info['db0_avg_ttl']}")

        # Optional: per-command stats
        if info['command_stats']:
            lines.append("# Command Stats")
            for cmd, count in sorted(info['command_stats'].items(), key=lambda x: -x[1]):
                lines.append(f"cmdstat_{cmd.decode().lower()}:calls={count}")

        return "\n".join(lines)