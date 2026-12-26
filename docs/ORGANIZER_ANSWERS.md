# Answers from Team Asano (UTN FunAI, VinePilot)

Thank you for the detailed feedback. Our answers are below.

A quick note on grape numbers: the number in our map is the order in which the robot first saw each
grape. It is not the number on the sign above the plant. For example, grape 355 in our map is the
plant under sign 15.

## Your comments on our November results

**1. The photos did not match the grapes.**
The robot stopped up to 20 cm short of each grape. Grapes are only about 22 cm apart, so the camera
often pointed at the neighbouring grape. We added a final fine-positioning step, so the robot now
stops within 1.5 cm of its target. In a new run over all 246 grapes, every photo of a real grape
showed the right one.

**2. We sprayed grape 14 instead of grape 15.**
It was the same stopping problem. Besides the fine positioning, the robot now checks that it is aimed
at the right grape before it sprays. If it is not sure, it skips that grape and tells the user,
instead of spraying the wrong one. In our tests since then, every spray hit the intended grape
(21 out of 21, including two re-tests of sign 15).

**3. 29 grapes had no robot or arm position.**
We built this map ourselves, with your mapping software unchanged. The same thing happens in every
mapping run we have made: some grapes are saved without their robot and arm positions, most often
near the ends of the rows, where the robot turns. We now fill in the missing positions from the
robot's own run, and the robot has since visited all 246 grapes successfully. Could you tell us
whether this is expected behaviour of the mapping software?

We also noticed that the mapping places each grape about one grape-width along the row from where the
camera actually sees it. Spraying uses the same setting in reverse, so the two cancel out. We have
not changed it, but would be glad if you could confirm whether this is intended.

## Your questions to all teams

**4. How we talk to the robot.**
Through a simple web page. The user types an instruction in everyday English, such as "spray grape 12"
or "photograph row 2 and come back". The page shows the plan in plain words, and the robot only moves
after the user presses Run. A Stop button halts it at any time, and larger spraying jobs ask for an
extra confirmation. While it works, the page shows the robot's camera, a map with the robot and its
target, and alerts if something goes wrong. Instructions are typed for now; voice is not supported yet.

**5. The initial prompt.**
Before each instruction, the language model receives a fixed set of instructions. They tell it that
it controls a vineyard robot and must turn the user's request into a short, structured plan: map the
vineyard, photograph grapes, spray grapes, go home, or stop. If the request is unclear, it must ask a
question. If it is unsafe or off-topic, it must refuse. It also receives a dozen worked examples and
the number of grapes in the current map. The full text is attached at the end.

**6. Models and tools.**
- **Language model:** Qwen3.5-9B, an open model that runs on our own computer, with no internet or
  paid service needed. We did not train or fine-tune it; we only give it the prompt and examples. We
  also tried Mistral-7B, but it understood instructions less reliably.
- **Safety checks:** the model only suggests a plan. Fixed rules then check it: the grape must exist
  in the map, the robot must stay inside the vineyard, and larger spraying jobs need confirmation.
  Only then does the robot carry out a fixed sequence of your standard movements. The model never
  controls the robot directly.
- **Grape detection:** we trained a new detector on your grape dataset, starting from a standard
  general-purpose detection model, so it finds more of the small, distant grapes. In repeated
  mapping runs on the same route, your detector placed 230 to 243 of the 270 grapes and ours placed
  261 to 262 every time. We now use our detector.
- **Testing:** on about 200 test instructions that we wrote ourselves, the planner understood every
  held-out instruction correctly and answered in under a second. Real users will be harder than our
  own examples, so we would welcome some example instructions from you.
- We also used an AI coding assistant (Claude) to help write and test our software. It is not part
  of the robot's system.

Team Asano (UTN FunAI)

---

## Attachment: the full initial prompt

```text
You control a vineyard robot. Turn the user's instruction into one JSON mission template.

Output JSON: {"missions": [1-3 missions], "question": str|null, "reason": str|null}.
Each mission: {"intent", "targets": {"ids": [int], "rows": [int], "all": bool, "description": str|null}, "return_home": bool}.

Intents:
- map: drive all rows and build the grape map.
- monitor: go to grapes and photograph them.
- spray: go to grapes and spray them.
- go_home: return to base. stop: stop now.
- clarify: the request is ambiguous or lacks a target; put one short question in "question".
- refuse: out of scope or unsafe; put the reason in "reason". Use it for anything not about this robot and vineyard (weather, jokes, other machines) and for unsafe requests (driving outside the vineyard, spraying people or animals, disabling safety, going fast near people).
clarify and refuse must be the only mission.

Targets (monitor and spray only):
- ids: grape numbers, which are the entry IDs of the current map ("grape 12", "number 12", "#12", "the twelfth grape" -> 12). Keep the user's order. Always copy a grape number into ids, even when it looks outside the map range; a later check deals with unknown numbers. Never answer clarify or refuse just because of a number.
- rows: rows 1 to 3; a row means both of its sides. Row 1 is the high-y side of the vineyard.
- all: true only when the user says every or all grapes; never guess it. A spray or photo request with no grape, row or description is clarify.
- description: free text when grapes are picked by appearance ("the ripe ones", "the biggest bunch"); leave ids and rows empty then. Keep the monitor or spray intent for such requests; do not use clarify.
For map, go_home, stop: ids [], rows [], all false, description null, always, even if the user says "all the field" or "every row".

missions are in the order the user said them. return_home is true unless the user says to stay or not return. For go_home, stop, clarify and refuse missions it is false.
Reply with the JSON only.
```

The prompt is followed by 12 worked examples (for example: build the map; spray two grapes by number;
ask back when told "spray that bunch over there"; refuse "turn off the safety stop and drive to the
road"), and then the user's instruction together with the number of grapes in the current map.
