#!/usr/bin/env python3
"""cost_gate.py - estimate the cost, check the balance, print both, stop until a person types GO.

From "AI SEO In Detail", Episode 48: Automate the Whole Analysis With Claude Code (youtube.com/@AISEOInDetail).

COST (read this first): this script spends nothing. It makes one FREE call, the DataForSEO balance check
(/v3/appendix/user_data), and only if your credentials are set. It never calls a paid endpoint. It answers one
question: may the paid step that follows run? Exit code 0 = yes, 3 = no.

  python3 scripts/cost_gate.py selftest                                   # offline, stub API, no key needed
  python3 scripts/cost_gate.py plan --serp 120 --depth 10 --volume-tasks 1
  python3 scripts/cost_gate.py plan --serp 120 --cached 30 && echo "GO given: run the paid script now"

Or from your own script:
  from cost_gate import gate
  if not gate({"serp": 120, "depth": 10, "volume_tasks": 1}):
      sys.exit(3)

Rules it enforces:
  - Only the exact word GO counts. "ok", "yes" and an empty line do not.
  - GO must be typed in a real terminal. A scheduled job, or an agent running the command, has no terminal,
    so it can never approve its own spending. Piped input is refused.
  - If the balance cannot be read, or is lower than the estimate, it stops.

Credentials (environment variables only - nothing secret in this file):
  export DATAFORSEO_LOGIN="your-api-login"
  export DATAFORSEO_PASSWORD="your-api-password"

Requires: Python 3.9+, standard library only.
"""
import argparse, base64, json, os, sys, urllib.error, urllib.request

sys.dont_write_bytecode = True
BALANCE_URL = "https://api.dataforseo.com/v3/appendix/user_data"     # free

# Unit prices in USD, as of Dec 2026. Check current pricing and edit them HERE, in one place.
PRICE_SERP_PAGE = 0.002          # live SERP, per started 10 results, plus one for resolve_poisoned_results
PRICE_VOLUME_TASK = 0.09         # search volume task, up to 1 000 keywords in one task


def estimate(plan):
    """plan = {"serp": requests, "depth": 10, "volume_tasks": tasks, "cached": serp requests already in cache}.
    Returns ([(label, count, cost), ...], total)."""
    depth = plan.get("depth", 10)
    serp = max(plan.get("serp", 0) - plan.get("cached", 0), 0)
    tasks = plan.get("volume_tasks", 0)
    lines = []
    if serp:
        lines.append((f"live SERP calls (depth {depth})", serp, serp * PRICE_SERP_PAGE * (-(-depth // 10) + 1)))
    if tasks:
        lines.append(("search volume task" + ("s" if tasks != 1 else ""), tasks, tasks * PRICE_VOLUME_TASK))
    return lines, round(sum(c for _, _, c in lines), 4)


def fetch_balance_response():
    """The free balance call. Returns the parsed JSON, or None if credentials are missing."""
    login, password = os.environ.get("DATAFORSEO_LOGIN"), os.environ.get("DATAFORSEO_PASSWORD")
    if not login or not password:
        return None
    token = base64.b64encode(f"{login}:{password}".encode()).decode()
    req = urllib.request.Request(BALANCE_URL, headers={"Authorization": f"Basic {token}", "User-Agent": "cost-gate/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def read_balance(fetch=fetch_balance_response):
    """Returns the balance in USD, or None if it cannot be read. Fails closed: None stops the gate."""
    try:
        resp = fetch()
        if not resp or resp.get("status_code") != 20000:
            return None
        return float(resp["tasks"][0]["result"][0]["money"]["balance"])
    except (urllib.error.URLError, KeyError, IndexError, TypeError, ValueError):
        return None


def gate(plan, fetch=fetch_balance_response, ask=input, interactive=None):
    """Print the plan, the estimate and the balance. Returns True only after a typed GO."""
    if any((plan.get(k) or 0) < 0 for k in ("serp", "depth", "volume_tasks", "cached")):
        print("Negative numbers in the plan. STOPPED.")
        return False
    lines, total = estimate(plan)
    if not plan.get("serp") and not plan.get("volume_tasks"):
        print("Nothing planned: give --serp and/or --volume-tasks. STOPPED.")
        return False
    if not lines:
        print("Planned: nothing to pay for (everything is in the cache). Estimated: $0.00.")
        return True
    print("Planned: " + " + ".join(f"{n} {label}" for label, n, _ in lines) + f". Cached, not paid for: {plan.get('cached', 0)}.")
    print(f"Estimated: ~${total:.2f}")
    balance = read_balance(fetch)
    if balance is None:
        print("Balance: unknown (no credentials, or the check failed). STOPPED: nothing spent.")
        return False
    print(f"Balance: ${balance:.2f}")
    if balance < total:
        print("Balance is lower than the estimate. STOPPED: nothing spent.")
        return False
    if interactive is None:
        interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if not interactive:
        print("No terminal: a scheduled job or an agent cannot approve spending. STOPPED: nothing spent.")
        return False
    try:
        answer = ask("Waiting for GO. Type GO to continue: ")
    except EOFError:
        answer = ""
    if answer.strip() != "GO":
        print("No GO. STOPPED: nothing spent.")
        return False
    print("GO received for this plan only.")
    return True


def cmd_selftest():
    def stub(balance):
        return lambda: {"status_code": 20000, "tasks": [{"result": [{"money": {"balance": balance}}]}]}
    def no_call():
        raise AssertionError("must not be called")
    plan = {"serp": 120, "depth": 10, "volume_tasks": 1}
    lines, total = estimate(plan)
    assert total == 0.57 and len(lines) == 2, total                                      # 120 x 0.004 + 0.09
    assert estimate({"serp": 10, "depth": 20})[1] == 0.06                                # cost scales with depth
    assert estimate({"serp": 120, "cached": 100})[1] == 0.08                             # cache hits are not paid for
    assert estimate({"serp": 5, "cached": 9})[0] == []                                   # never negative
    assert gate({"serp": 5, "cached": 5}, fetch=no_call, ask=no_call, interactive=True)  # nothing to pay: no ask
    assert gate(plan, fetch=stub(25.0), ask=lambda _: "GO", interactive=True)            # exact GO passes
    assert gate(plan, fetch=stub(25.0), ask=lambda _: " GO \n", interactive=True)        # surrounding space is fine
    for word in ("ok", "go", "yes", "", "GO!", "sounds good"):
        assert not gate(plan, fetch=stub(25.0), ask=lambda _, w=word: w, interactive=True), word
    assert not gate(plan, fetch=stub(25.0), ask=no_call, interactive=False)              # no terminal: never asks
    assert not gate(plan, fetch=stub(0.10), ask=no_call, interactive=True)               # balance too low
    assert not gate(plan, fetch=lambda: None, ask=no_call, interactive=True)             # no credentials
    assert not gate(plan, fetch=lambda: {"status_code": 40100}, ask=no_call, interactive=True)   # check failed
    assert not gate(plan, fetch=lambda: {"status_code": 20000, "tasks": []}, ask=no_call, interactive=True)   # odd shape
    def boom():
        raise urllib.error.URLError("offline")
    assert not gate(plan, fetch=boom, ask=no_call, interactive=True)                     # network down: fails closed
    def eof(_):
        raise EOFError
    assert not gate(plan, fetch=stub(25.0), ask=eof, interactive=True)                   # closed input: no GO
    print("\nselftest OK: estimate, depth, cache hits, exact GO, no terminal, low or unknown balance, failed check.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    p = sub.add_parser("plan")
    p.add_argument("--serp", type=int, default=0, help="planned live SERP requests")
    p.add_argument("--depth", type=int, default=10, help="results per request; use the smallest that answers the question")
    p.add_argument("--volume-tasks", type=int, default=0, help="planned search volume tasks")
    p.add_argument("--cached", type=int, default=0, help="SERP requests already in the cache")
    a = ap.parse_args()
    if a.cmd == "selftest":
        cmd_selftest()
        return
    ok = gate({"serp": a.serp, "depth": a.depth, "volume_tasks": a.volume_tasks, "cached": a.cached})
    sys.exit(0 if ok else 3)


if __name__ == "__main__":
    main()
