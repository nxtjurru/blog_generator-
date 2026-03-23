import json
import os
import sys
import requests
import time

class PexelsKeyRotator:
    def __init__(self, keys: list[str], state_file: str, slot_limit: int = 200):
        self.keys = keys
        self.state_file = state_file
        self.slot_limit = slot_limit
        self.state = {
            "active_key_index": 0,
            "calls_in_current_slot": 0,
            "slot_limit": slot_limit,
            "total_calls_per_key": [0] * len(keys)
        }
        self._load_state()

        print(f"  [ROTATOR] Loaded state — Key {self.state['active_key_index'] + 1} active | {self.state['calls_in_current_slot']}/{self.state['slot_limit']} calls in current slot")

    def _load_state(self):
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                
                self.state["active_key_index"] = data.get("active_key_index", 0)
                self.state["calls_in_current_slot"] = data.get("calls_in_current_slot", 0)
                self.state["slot_limit"] = data.get("slot_limit", self.slot_limit)
                
                loaded_totals = data.get("total_calls_per_key", [])
                totals = []
                for i in range(len(self.keys)):
                    totals.append(loaded_totals[i] if i < len(loaded_totals) else 0)
                self.state["total_calls_per_key"] = totals
                
            except Exception as e:
                print(f"  [ROTATOR] Warning: Could not read state file ({e}). Using default state.")

        if self.state["active_key_index"] >= len(self.keys) or self.state["active_key_index"] < 0:
            self.state["active_key_index"] = 0
            self.state["calls_in_current_slot"] = 0

    def _save_state(self):
        tmp_path = self.state_file + ".tmp"
        os.makedirs(os.path.dirname(os.path.abspath(self.state_file)), exist_ok=True)
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=2)
            os.replace(tmp_path, self.state_file)
        except Exception as e:
            print(f"  [ROTATOR] Error saving state: {e}")

    def get_current_key(self) -> str:
        return self.keys[self.state["active_key_index"]]

    def record_call(self):
        idx = self.state["active_key_index"]
        self.state["calls_in_current_slot"] += 1
        self.state["total_calls_per_key"][idx] += 1
        
        if self.state["calls_in_current_slot"] >= self.state["slot_limit"]:
            next_idx = (idx + 1) % len(self.keys)
            self.state["active_key_index"] = next_idx
            self.state["calls_in_current_slot"] = 0
            
            cycle_str = "→".join(f"K{i+1}" for i in range(len(self.keys)))
            print(f"  [ROTATOR] *** Slot complete — Key {idx + 1} → Key {next_idx + 1} (cycle: {cycle_str}→K1) ***")
            
        self._save_state()

    def validate_keys(self):
        for i, key in enumerate(self.keys):
            if not key or key == "YOUR_PEXELS_API_KEY_HERE":
                print(f"  [ROTATOR] ERROR: Key {i+1} (PEXELS_API_KEY_{i+1}) is missing or rejected. Check .env")
                sys.exit(1)
                
            try:
                resp = requests.get(
                    "https://api.pexels.com/v1/search",
                    headers={"Authorization": key},
                    params={"query": "test", "per_page": 1},
                    timeout=10
                )
                if resp.status_code == 403:
                    print(f"  [ROTATOR] ERROR: Key {i+1} (PEXELS_API_KEY_{i+1}) is missing or rejected. Check .env")
                    sys.exit(1)
            except Exception as e:
                print(f"  [ROTATOR] ERROR: Failed to validate Key {i+1}: {e}")
                sys.exit(1)
            time.sleep(1)
                
        print(f"  [ROTATOR] All {len(self.keys)} keys validated successfully")
        
    def print_summary(self):
        totals_str = ", ".join(f"Key{i+1}={t}" for i, t in enumerate(self.state["total_calls_per_key"]))
        total_calls = sum(self.state["total_calls_per_key"])
        rotations = total_calls // self.slot_limit
        active = self.state["active_key_index"] + 1
        print(f"  Key rotations: {rotations} | Lifetime calls: {totals_str} | Active: Key {active} ({self.state['calls_in_current_slot']}/{self.slot_limit})")
