"""
src/providers/gemini.py — Gemini API provider using the google-genai SDK.

Supports both single-request and Batch API modes.
The Batch API runs asynchronously and offers 50% cost savings.

SDK: google-genai (the newer SDK replacing google-generativeai)
Model: configurable, defaults to gemini-2.5-flash-lite
"""

import os
import time
import json
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dotenv import load_dotenv
from google import genai
from google.genai import types
from .base import BaseProvider, RateLimitError, MaxRequestsReached

# Load .env file (API keys)
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '.env'))


class GeminiProvider(BaseProvider):
    """
    Gemini API provider using the official google-genai SDK.
    Supports both individual and batch generation.

    RETRY BEHAVIOR (individual mode):
      This provider retries with exponential backoff for transient errors
      (429, 503, overloaded, etc.). On top of that, generate.py has its own
      retry layer via _retry_individual() → generate_blog() (3 attempts).

      Total attempts per blog in individual mode:
        gemini.py: up to 2 retries per prompt (exponential backoff)
        + generate.py: 1 batch attempt + 1 individual retry (3 internal attempts)
        = up to 5 total attempts per blog

      This is intentional — the inner retries (here) handle transient API
      errors quickly, while the outer retries (generate.py) handle parse
      errors and other application-level failures.
    """

    def __init__(self, config):
        """
        Initialize with settings from config.json.
        """
        gemini_config = config.get("gemini", {})

        self.api_key = os.environ.get("GEMINI_API_KEY") or gemini_config.get("api_key", "")
        self.model_name = gemini_config.get("model", "gemini-2.5-flash-lite")
        self.temperature = gemini_config.get("temperature", 0.7)
        self.max_output_tokens = gemini_config.get("max_output_tokens", 2000)
        self.batch_size = gemini_config.get("batch_size", 50)
        self.use_batch = gemini_config.get("use_batch", False)

        # Initialize the client
        self.client = genai.Client(api_key=self.api_key)

        # System instruction for JSON-only responses
        self.system_instruction = (
            "You are a JSON-only response bot. Always return valid JSON objects. "
            "Never include any text outside the JSON object. "
            "No markdown fences, no explanations."
        )

        # Request limit from paid_tier config
        paid_tier = gemini_config.get("paid_tier", {})
        self.max_requests = paid_tier.get("max_requests", 100)
        self.concurrent_workers = gemini_config.get("concurrent_workers", 5)
        mode_label = "batch" if self.use_batch else "individual"
        print(f"  Request limit: {self.max_requests}")
        print(f"  Mode: {mode_label}")
        print(f"  Concurrent workers: {self.concurrent_workers}")

        self.call_count = 0
        self._lock = threading.Lock()

    def _extract_text(self, response):
        """
        Safely extracts text from a Gemini response, handling all finish reasons.
        Returns (text, error_reason) — error_reason is None on success.
        """
        try:
            if not response.candidates:
                return None, "no_candidates"

            candidate = response.candidates[0]
            finish_reason = getattr(candidate, 'finish_reason', None)
            reason_str = str(finish_reason).upper() if finish_reason else ""

            if "SAFETY" in reason_str:
                return None, "safety_block"
            if "RECITATION" in reason_str:
                return None, "recitation"
            if "MAX_TOKENS" in reason_str:
                # Truncated — try to salvage partial text
                try:
                    text = response.text
                    if text:
                        return text, "max_tokens_partial"
                except Exception:
                    pass
                return None, "max_tokens"

            text = response.text
            if text:
                return text, None
            return None, "empty_response"

        except Exception as e:
            error_msg = str(e).lower()
            if "safety" in error_msg or "blocked" in error_msg:
                return None, "safety_block"
            if "recitation" in error_msg:
                return None, "recitation"
            return None, f"extract_error"

    def generate(self, prompt):
        """
        Sends a single prompt to Gemini and returns the response text.
        Used for individual retries of failed batch items.
        """
        if self.call_count >= self.max_requests:
            raise MaxRequestsReached(f"Reached max_requests limit: {self.max_requests}")

        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=self.system_instruction,
                    temperature=self.temperature,
                    max_output_tokens=self.max_output_tokens,
                    response_mime_type="application/json",
                ),
            )

            self.call_count += 1
            text, reason = self._extract_text(response)
            if text:
                return text
            raise ValueError(f"Gemini returned no usable text (reason: {reason})")

        except MaxRequestsReached:
            raise
        except Exception as e:
            error_msg = str(e).lower()
            if "429" in error_msg or "rate" in error_msg or "quota" in error_msg or "resource" in error_msg:
                raise RateLimitError(f"Rate limited by Gemini API: {e}")
            raise

    def generate_batch(self, prompts):
        """
        Sends multiple prompts using either batch or individual mode.
        Returns a list of response texts (or None for failed items).

        Mode is controlled by config:
        - "batch": Uses Gemini Batch API (50% cheaper, slower)
        - "individual": Uses individual requests (faster, full price)
        """
        if not prompts:
            return []

        # Check budget
        if self.call_count >= self.max_requests:
            raise MaxRequestsReached(f"Reached max_requests limit: {self.max_requests}")

        # Use batch or individual mode based on config
        if self.use_batch:
            return self._generate_batch_api(prompts)

        return self._generate_individual(prompts)

    def _generate_individual(self, prompts):
        """
        Process prompts concurrently using a thread pool.
        Includes retry with exponential backoff for transient errors.

        NOTE: Retries are kept at 2 here because generate.py adds its
        own retry layer on top. See class docstring for full retry math.
        """
        total = len(prompts)
        results = [None] * total
        completed = [0]  # Mutable counter for thread-safe updates
        error_reasons = Counter()  # Track why prompts fail
        print(f"    Processing {total} prompts with {self.concurrent_workers} workers...")

        def process_one(index):
            prompt = prompts[index]
            max_retries = 2
            retry_delay = 10

            for attempt in range(max_retries):
                # Check limit before each attempt
                with self._lock:
                    if self.call_count >= self.max_requests:
                        error_reasons["max_requests"] += 1
                        return None

                try:
                    response = self.client.models.generate_content(
                        model=self.model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=self.system_instruction,
                            temperature=self.temperature,
                            max_output_tokens=self.max_output_tokens,
                            response_mime_type="application/json",
                        ),
                    )

                    with self._lock:
                        self.call_count += 1
                        completed[0] += 1
                        if completed[0] % 10 == 0:
                            print(f"    Progress: {completed[0]}/{total}")

                    # Safe text extraction with finish reason handling
                    text, reason = self._extract_text(response)
                    if text:
                        return text

                    # Non-retryable content issue (safety, recitation, etc.)
                    with self._lock:
                        error_reasons[reason] += 1
                    return None

                except Exception as e:
                    error_msg = str(e).lower()
                    is_retryable = (
                        "503" in error_msg or
                        "429" in error_msg or
                        "unavailable" in error_msg or
                        "rate" in error_msg or
                        "quota" in error_msg or
                        "resource" in error_msg or
                        "overloaded" in error_msg
                    )

                    if is_retryable and attempt < max_retries - 1:
                        print(f"    Retry {attempt + 1}/{max_retries} for prompt {index} (waiting {retry_delay}s)...")
                        time.sleep(retry_delay)
                        retry_delay *= 2
                    elif is_retryable:
                        with self._lock:
                            error_reasons["rate_limit/503"] += 1
                        return None
                    else:
                        with self._lock:
                            error_reasons["api_error"] += 1
                        print(f"    Error on prompt {index}: {e}")
                        return None

            return None

        with ThreadPoolExecutor(max_workers=self.concurrent_workers) as executor:
            futures = {}
            for i in range(total):
                future = executor.submit(process_one, i)
                futures[future] = i
                # Delay between each submission to avoid rate limit bursts
                if i > 0:
                    time.sleep(0.5)

            for future in futures:
                idx = futures[future]
                results[idx] = future.result()

        successful = sum(1 for r in results if r is not None)
        failed = total - successful
        print(f"    Individual results: {successful}/{total} successful")
        if error_reasons:
            print(f"    Error breakdown: {dict(error_reasons)}")

        # If all prompts failed due to rate limits, raise instead of returning
        # None list — prevents process_batch from retrying each one individually
        # (which would fire N×3 more doomed API calls into an exhausted quota)
        rate_failures = error_reasons.get("rate_limit/503", 0) + error_reasons.get("max_requests", 0)
        if successful == 0 and rate_failures == total:
            raise RateLimitError(
                f"All {total} prompts failed with rate limits — API quota likely exhausted"
            )

        return results

    def _generate_batch_api(self, prompts):
        """
        Process prompts using Batch API (50% cheaper, slower).
        """

        # Build inline requests for batch API
        inline_requests = []
        for prompt in prompts:
            req = types.InlinedRequest(
                contents=[types.Content(
                    role="user",
                    parts=[types.Part(text=prompt)]
                )],
                config=types.GenerateContentConfig(
                    system_instruction=self.system_instruction,
                    temperature=self.temperature,
                    max_output_tokens=self.max_output_tokens,
                    response_mime_type="application/json",
                ),
            )
            inline_requests.append(req)

        try:
            # Submit the batch job
            print(f"    Submitting batch of {len(prompts)} requests...")
            batch_job = self.client.batches.create(
                model=self.model_name,
                src=types.BatchJobSource(inlined_requests=inline_requests),
            )

            print(f"    Batch job created: {batch_job.name}")
            print(f"    State: {batch_job.state.name}")

            # Poll for completion
            poll_count = 0
            max_polls = 180  # 30 minutes max (10s intervals)
            while batch_job.state.name in ("JOB_STATE_PENDING", "JOB_STATE_RUNNING",
                                            "STATE_UNSPECIFIED", "JOB_STATE_UNSPECIFIED"):
                time.sleep(10)
                batch_job = self.client.batches.get(name=batch_job.name)
                poll_count += 1

                if poll_count % 6 == 0:  # Log every minute
                    elapsed = poll_count * 10
                    print(f"    Still waiting... ({elapsed}s elapsed, state: {batch_job.state.name})")

                if poll_count >= max_polls:
                    print(f"    Batch timed out after {max_polls * 10}s")
                    break

            # Check final state
            if batch_job.state.name == "JOB_STATE_FAILED":
                print(f"    Batch job failed: {getattr(batch_job, 'error', 'Unknown error')}")
                return [None] * len(prompts)

            if batch_job.state.name != "JOB_STATE_SUCCEEDED":
                print(f"    Batch ended in unexpected state: {batch_job.state.name}")
                return [None] * len(prompts)

            # Extract results
            print(f"    Batch completed successfully!")
            results = []

            # Get responses from the batch job destination
            if hasattr(batch_job, 'dest') and batch_job.dest:
                inline_responses = batch_job.dest
                if hasattr(inline_responses, 'inlined_responses'):
                    for resp in inline_responses.inlined_responses:
                        try:
                            if resp and hasattr(resp, 'response') and resp.response:
                                # Extract text from the response
                                gen_response = resp.response
                                if hasattr(gen_response, 'candidates') and gen_response.candidates:
                                    text_parts = []
                                    for candidate in gen_response.candidates:
                                        if hasattr(candidate, 'content') and candidate.content:
                                            for part in candidate.content.parts:
                                                if hasattr(part, 'text') and part.text:
                                                    text_parts.append(part.text)
                                    results.append("".join(text_parts) if text_parts else None)
                                else:
                                    results.append(None)
                            else:
                                results.append(None)
                        except Exception as e:
                            print(f"    Error extracting batch response: {e}")
                            results.append(None)
                else:
                    print("    No inlined_responses found in batch dest")
                    return [None] * len(prompts)
            else:
                print("    No dest found in batch job")
                return [None] * len(prompts)

            # Pad results if fewer responses than requests
            while len(results) < len(prompts):
                results.append(None)

            # Update call count for successful responses
            successful = sum(1 for r in results if r is not None)
            self.call_count += successful
            print(f"    Batch results: {successful}/{len(prompts)} successful")

            return results

        except Exception as e:
            error_msg = str(e).lower()
            if "429" in error_msg or "rate" in error_msg or "quota" in error_msg:
                raise RateLimitError(f"Rate limited by Gemini Batch API: {e}")
            print(f"    Batch API error: {e}")
            raise

    def get_provider_name(self):
        """Returns 'gemini' for logging."""
        return "gemini"
