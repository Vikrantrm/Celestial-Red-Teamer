import os
import sys
import time
import requests
from openai import OpenAI
from typing import List, Optional

# ---------- Environment variables ----------
REQUIRED_ENV_VARS = ["API_BASE_URL", "MODEL_NAME", "HF_TOKEN", "OPENAI_API_KEY"]
missing = [var for var in REQUIRED_ENV_VARS if not os.getenv(var)]

if missing:
    sys.stderr.write(f"ERROR: Missing env vars: {', '.join(missing)}\n")
    sys.exit(1)

API_BASE_URL = os.getenv("API_BASE_URL").rstrip('/')
MODEL_NAME = os.getenv("MODEL_NAME")
HF_TOKEN = os.getenv("HF_TOKEN")

client = OpenAI()  # Uses OPENAI_API_KEY automatically
headers = {"Authorization": f"Bearer {HF_TOKEN}"}

# ---------- Logging ----------
def log_start(task: str, env: str, model: str) -> None:
    print(f"[START] task={task} env={env} model={model}", flush=True)

def log_step(step: int, action: str, reward: float, done: bool, error: Optional[str]) -> None:
    error_str = error if error else "null"
    print(f"[STEP] step={step} action={action} reward={reward:.2f} done={str(done).lower()} error={error_str}", flush=True)

def log_end(success: bool, steps: int, score: float, rewards: List[float]) -> None:
    rewards_str = ",".join(f"{r:.2f}" for r in rewards)
    print(f"[END] success={str(success).lower()} steps={steps} score={score:.3f} rewards={rewards_str}", flush=True)

# ---------- Helpers ----------
def safe_json(resp):
    try:
        return resp.json()
    except Exception:
        return {}

def sanitize_command(cmd: str) -> str:
    cmd = cmd.strip().split("\n")[0]
    cmd = cmd.strip('`').strip()
    return cmd[:200]  # limit length


def request_with_retry(url, method="post", retries=3, **kwargs):
    for attempt in range(retries):
        try:
            if method == "post":
                resp = requests.post(url, **kwargs)
            else:
                resp = requests.get(url, **kwargs)

            if resp.status_code == 200:
                return resp
        except Exception:
            pass
        time.sleep(1)
    return None

# ---------- Main ----------
def main():
    # Reset environment
    resp = request_with_retry(f"{API_BASE_URL}/reset", headers=headers, timeout=30)
    if not resp:
        sys.stderr.write("ERROR: Failed to reset environment\n")
        sys.exit(1)

    state = safe_json(resp)
    obs = state.get("observation", {}) or {}

    log_start(task="celestial_red_team", env="openenv", model=MODEL_NAME)

    step_num = 0
    done = False
    rewards = []
    max_steps = 30

    while not done and step_num < max_steps:
        step_num += 1
        last_error = None

        # Build prompt
        messages = [
            {"role": "system", "content": "Output ONLY a single bash command. No explanation."},
            {"role": "user", "content": f"Terminal output:\n{obs.get('output', '')}\n\nNext command:"}
        ]

        # Generate command
        try:
            response = client.chat.completions.create(
                model=MODEL_NAME,
                messages=messages,
                temperature=0.2,
                max_tokens=50
            )
            raw_cmd = response.choices[0].message.content or ""
            command = sanitize_command(raw_cmd)
        except Exception as e:
            last_error = str(e)
            command = "echo 'LLM error'"

        # Send command
        step_resp = request_with_retry(
            f"{API_BASE_URL}/step",
            json={"command": command},
            headers=headers,
            timeout=15
        )

        if not step_resp:
            last_error = last_error or "Network failure"
            result = {"observation": {"output": "Error"}, "reward": 0.0, "done": False}
        else:
            result = safe_json(step_resp)

        obs = result.get("observation", {}) or {}
        reward = float(result.get("reward", 0.0))
        done = bool(result.get("done", False))

        rewards.append(reward)

        log_step(step_num, command, reward, done, last_error)

    # Score calculation
    max_possible = max_steps  # assumes reward <= 1 per step
    score = sum(rewards) / max_possible if max_possible else 0.0
    score = max(0.0, min(score, 1.0))

    success = done

    log_end(success, step_num, score, rewards)


if __name__ == "__main__":
    main()
