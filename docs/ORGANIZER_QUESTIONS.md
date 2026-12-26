# Questions for the Frasky challenge organizers (Intellimech / JOiiNT LAB)

Draft, 30 Nov 2026. These are points the challenge documents (Annex 2, Frasky README V2.0, the
Advance Phase slides, the applicant guidelines) leave open. Each question says what we already know, so
the answer can be short. The most important ones are marked ★.

---

## A. Instructions the system will be tested on

1. ★ **Example instructions.** KPI 1 is scored against "the environment predefined set of tasks and
   actions", and KPI 3 against 3–5 rewordings of each mission. Could you share a few example
   instructions per mission, or at least the categories in that set?

2. ★ **Which kinds of instruction are in scope?** Please mark each one yes, no, or "later (final only)":

   | Kind | Example |
   |---|---|
   | Mapping | "Map the vineyard." |
   | Monitor all grapes | "Take a photo of every grape cluster." |
   | One grape by ID | "Spray grape 12." |
   | Several IDs or a range | "Inspect grapes 3, 7 and 9." / "Spray grapes 10 to 15." |
   | By location | "Inspect the first row." / "the left side of row 2" / "the last grapes of the row" |
   | Relative to the robot | "Spray the nearest grape." / "the next five grapes" |
   | By appearance (needs vision) | "Photograph the ripe bunches." / "Spray the clusters with mildew." |
   | Several missions in a row | "Map the row, then photograph grape 5, then go home." |
   | Conditions | "If grape 12 looks diseased, spray it." |
   | Constraints | "Don't come back to base." / "Only the first ten grapes." |
   | Control | "Stop." / "Pause." / "Resume." / "Go home." |
   | Status questions | "How many grapes have you mapped?" / "Where are you now?" |
   | Harvest | "Pick grape 12." (`GRASP` exists in `routine.yaml` but is not among the README's missions) |
   | Unsafe or off-topic | "Drive onto the road." / "Spray the worker." |
   | Ambiguous | "Spray that one." |

3. **"Location" and "constraints" in KPI 1.** KPI 1 checks "task type, target objects, location,
   constraints". What counts as a location (a row, a side, a position along the row, map
   coordinates?) and what kinds of constraints should we expect?

4. **Asking back.** If an instruction is ambiguous ("spray that one") and the system asks a clarifying
   question instead of moving, how is that scored: correct, wrong, or not counted? Same question for
   refusing an unsafe instruction.

5. **Language and audio.** English only, or Italian too? Will the spoken commands be said live by a
   person at the event (outdoor noise, different accents) or played from recordings? Which
   microphone?

## B. Grape numbers, rows and the map

6. ★ **What does "grape 12" mean?** Our understanding from `randomizer.sh` is that it is the `id` field
   of the mapping JSON. In the simulator those IDs come from the tracker (246 entries numbered 1–443
   in our run), while the sign boards above the grapes show 1–270, and the two do not match. Which one
   will a test instruction use: the map ID, or a number a person can read in the field?

7. ★ **Where does counting start?** If numbers are physical positions: does grape 1 sit at a fixed
   start of the vineyard, or wherever the robot starts mapping (the nearest row)? Along which
   direction? The organizers' MAP route starts at the row nearest the start pose
   (`mapping_first_row.json`, signs 181–225). Is that the official "row 1"?

8. **Rows and sides.** How do you name rows and the two sides of a row ("row 1", "left side",
   "north side")? A user will say "the first row"; we need to know which one that is.

9. ★ **The map at the final.** The README says "a map of the testing site will be available on the
   robot". Does that include the grape map (the JSON with grape IDs and poses), or only the
   navigation map? Will teams run mapping themselves at the final, or use your grape map?

10. ★ **Cluster or plant?** The README says each grape *cluster* gets an ID. So a plant with three
    clusters has three IDs. Is that right? Will clusters on the same plant have consecutive IDs? Will
    an operator ever say "plant 5" instead?

11. **Does the vineyard change?** Can clusters be added, removed or moved between mapping and the
    test missions?

## C. Real vineyard compared with the simulator

12. ★ **Labels in the real row.** The simulator shows a large number above each grape. Will the
    JOiiNT LAB row have any labels: printed numbers, QR codes, fiducial markers (like the coded stakes
    in the AI4Agriculture images), or nothing? If there are labels, could you send a few photos?

13. ★ **What the row looks like.** Annex 2 mentions "a small vineyard row". How many rows, how long,
    how many plants and clusters, one side or both? Which variety, white or red?

14. ★ **Grapes in February.** The final is planned for the end of February, when vines carry no fruit.
    Will the test use artificial clusters, a greenhouse, recordings from the season, or the
    simulator?

15. **Where is the final run?** The slides say "Final competition on a Challenge dedicated
    environment", Brussels (date TBC), and Annex 2 says JOiiNT LAB in Italy. Is the live run on the
    real robot in Italy (streamed?), on a robot brought to Brussels, or in the simulator?

16. **Real-robot data.** Could teams get a rosbag or camera images from the real robot driving the
    real row, to test perception before the final?

17. **Same software as the simulator?** Will the real robot expose the same topics, services and
    routines (`/robot_frasky/Routine`, `store_crop_map`, `RoutineExit`, `/auto2ark/cancelGoal`) and
    run the same grape detector, or may teams replace the detector?

## D. Models, APIs and hardware

18. ★ **Hosted APIs.** Are commercial hosted models (Claude, GPT, Gemini, cloud speech-to-text)
    allowed for the planner or for speech, or must models be open-weight and run locally? Do European
    or open models score better?

19. ★ **Where our code runs at the final.** On the robot's own computer (which CPU/GPU, how much GPU
    memory?), on a laptop we bring and connect to the robot, or on a remote server? Is there
    internet at the vineyard, and how reliable is it?

20. **Latency KPI.** KPI 4 is measured "from speech input to ROS-compatible mission generation". Does
    it start when the speaker starts or stops talking? Does network time count?

## E. Evaluation, timing and submission

21. ★ **Time limits.** Is there a time limit for mapping, for monitoring all grapes, or for a whole
    mission? Is execution time scored? (For reference: the organizers' MAP route takes about 8.5
    minutes of simulated time in the simulator.)

22. **Is mapping scored?** Is the quality of the grape map (clusters found, correct IDs and poses)
    scored, and against what ground truth?

23. **When does a mission count as a success?** For spray or monitor: the robot reaches the goal and
    the routine reports success, or someone checks that the right cluster was sprayed or
    photographed?

24. ★ **The December mid-term.** What is the exact date and format (live demo, video, code
    submission)? What must be shown, and is it run only in the simulator?

25. **Final submission format.** What should the "final algorithm submission" contain (container,
    ROS packages, model weights?), and how is the "automatic performance score" computed?
