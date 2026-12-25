"""Talk to a running Genie from the terminal.

    python scripts/talk.py --diet veg --allergens peanut --city Bengaluru "something spicy under 300" "make it two" yes
"""

import argparse
import json
import sys

import httpx

sys.stdout.reconfigure(encoding="utf-8")
p = argparse.ArgumentParser()
p.add_argument("messages", nargs="+")
p.add_argument("--diet", default="nonveg")
p.add_argument("--allergens", default="")
p.add_argument("--city", default="Bengaluru")
p.add_argument("--budget", type=int)
p.add_argument("--url", default="http://127.0.0.1:8000")
p.add_argument("--source", default="text")
a = p.parse_args()
profile = {"diet": a.diet, "allergens": [x for x in a.allergens.split(",") if x], "city": a.city, "budget": a.budget}
token = httpx.post(f"{a.url}/api/eval/token", json=profile).raise_for_status().json()["token"]
conversation = None
for message in a.messages:
    print(f"\n> {message}")
    body = {"message": message, "conversation_id": conversation, "source": a.source}
    with httpx.stream("POST", f"{a.url}/api/chat", json=body, headers={"Authorization": f"Bearer {token}"},
                      timeout=60) as r:
        event = ""
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                d = json.loads(line[6:])
                if event == "text":
                    print("  " + d["text"])
                elif event == "tool" and d["status"] != "running":
                    print(f"    [{d['status']}] {d['name']} {json.dumps(d['args'], ensure_ascii=False)} "
                          f"-> {d.get('summary')} ({d['ms']} ms)")
                elif event == "component":
                    print(f"    <{d['name']}>")
                elif event == "done":
                    conversation = d["conversation_id"]
                    print(f"    {d['tool_calls']} tools, {d['latency_ms']} ms")
