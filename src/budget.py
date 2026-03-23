"""
src/budget.py — Tracks API call count, cost, and enforces limits.

Counts every API call and stops the pipeline BEFORE going over the limit.
The check happens BEFORE each call, not after.
"""

class BudgetTracker:
    """
    Tracks API call usage, cost, and enforces the max_api_calls limit.

    State tracked:
    - calls_made: total calls across all runs (cumulative)
    - total_input_tokens: estimated input tokens used
    - total_output_tokens: estimated output tokens used

    All state is serializable (to_dict) and restorable (restore)
    so it survives restarts via the checkpoint system.
    """

    # Gemini 2.5 Flash Lite pricing (per 1M tokens)
    INPUT_COST_PER_MILLION = 0.10
    OUTPUT_COST_PER_MILLION = 0.40

    # Estimated tokens per blog (adjust based on your actual usage)
    EST_INPUT_TOKENS = 1000
    EST_OUTPUT_TOKENS = 1200

    def __init__(self, max_api_calls):
        """
        Initialize the budget tracker.

        Args:
            max_api_calls: hard limit on total API calls (from config)
        """
        self.max_api_calls = max_api_calls
        self.calls_made = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    def can_make_call(self):
        """
        Checks whether we're allowed to make another API call.
        Called BEFORE every single API call.

        Returns:
            (bool, str) — (True, "") if allowed,
                          (False, "reason") if not.
        """
        if self.calls_made >= self.max_api_calls:
            return False, f"Reached max API calls limit ({self.max_api_calls})"

        return True, ""

    def record_call(self, input_tokens=None, output_tokens=None):
        """
        Records that one API call was successfully made.
        Called AFTER each successful API call.

        Args:
            input_tokens: actual input tokens (uses estimate if None)
            output_tokens: actual output tokens (uses estimate if None)
        """
        self.calls_made += 1
        self.total_input_tokens += input_tokens or self.EST_INPUT_TOKENS
        self.total_output_tokens += output_tokens or self.EST_OUTPUT_TOKENS

    def get_cost(self):
        """
        Calculates the estimated cost based on token usage.

        Returns:
            float: estimated cost in USD
        """
        input_cost = (self.total_input_tokens / 1_000_000) * self.INPUT_COST_PER_MILLION
        output_cost = (self.total_output_tokens / 1_000_000) * self.OUTPUT_COST_PER_MILLION
        return input_cost + output_cost

    def get_cost_string(self):
        """
        Returns a formatted cost string.
        """
        return f"${self.get_cost():.4f}"

    def print_summary(self):
        """
        Prints a summary of API usage and cost.
        """
        print(f"\n  -- Budget Summary --")
        print(f"  Calls made: {self.calls_made}/{self.max_api_calls}")
        print(f"  Est. input tokens: {self.total_input_tokens:,}")
        print(f"  Est. output tokens: {self.total_output_tokens:,}")
        print(f"  Est. cost: {self.get_cost_string()}")

    def to_dict(self):
        """
        Serializes the tracker state to a dict for checkpoint saving.
        """
        return {
            "calls_made": self.calls_made,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
        }

    def restore(self, state_dict):
        """
        Restores tracker state from a checkpoint dict.
        Called when generate.py resumes from a previous run.
        """
        self.calls_made = state_dict.get("calls_made", 0)
        self.total_input_tokens = state_dict.get("total_input_tokens", 0)
        self.total_output_tokens = state_dict.get("total_output_tokens", 0)
