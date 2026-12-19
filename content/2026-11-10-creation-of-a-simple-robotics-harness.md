---
title: Creation of a Simple Robotics Harness
date: 2026-11-10
reading_time: 9
---

At the end of my [previous post](2026-09-21-multi-agent-systems.html), I promised (mostly to keep myself honest) that I would eventually step outside pure coding sandboxes and think about how AI systems interact with the physical world. What I did not anticipate is how quickly a weekend of wiring a language model to a tiny simulated duck would cure me of half the vocabulary currently floating around AI engineering.

Spend ten minutes reading about _agentic systems_ right now and you will drown in abstractions: tool registries, state graphs, handoff routers, memory buses, and "harnesses" that ship with forty dependencies before sending a single HTTP request. Somewhere in that stack of wrappers, a remarkably simple mechanism started looking like dark magic.

So let's strip the mystique right off the word. **An agent harness is not a cognitive architecture.** Whether your agent is editing files in `bash` or trying not to faceplant a bipedal robot in MuJoCo, a harness is just four operations in a `for` loop:

1. **Pre-print the invariants** of the world at the top of the context window.
2. **Decode tokens** until the model emits an action delimiter—and **halt generation mid-stream** via `stop` sequences before the model can hallucinate what happened next.
3. **Advance the external world** deterministically (run the shell command, or step rigid-body physics for $0.7\text{ s}$).
4. **Append the measured state** back onto the token stream and press _continue_.

That is the entire trick. To see how far that bare loop goes when `exit code 1` is replaced by gravity, I built a ~140-line, zero-framework robotics harness ([`microduck-harness`](https://github.com/Prasoon1207/microduck-harness)) around [Pollen Robotics' MicroDuck](https://github.com/pollen-robotics/microduck_rl)—a $780\text{ g}$, 14-degree-of-freedom bipedal duck—inside MuJoCo. No pre-trained reinforcement learning policies, no ONNX locomotion controllers, and no vision encoders underneath: just raw 14-D servo trajectory chunks (`<action_chunk>`) going out, and structured physical telemetry (`<observation>`) coming back.

---

## What a harness actually does at the token level

A pure next-token predictor has an awkward habit when left unsupervised: if you ask it to emit `<thought>` and `<action_chunk>`, it will cheerfully keep typing `<observation>Success! I touched the target!</observation>` right afterwards. Why wouldn't it? In pre-training, transcripts contain both sides of the interaction.

A harness turns an autoregressive language model into a closed-loop controller by passing `stop=["</action_chunk>", "</done>"]` directly to the inference endpoint. The instant the model closes `</action_chunk>`, the server cuts the stream. One practical quirk worth noting if you build your own client across OpenAI, Gemini, and Anthropic: most APIs strip the matched stop string from the returned text, so your client has to re-attach `</action_chunk>` before appending the assistant turn back into history.

Once intercepted, our harness validates the JSON waypoint list, interpolates the 14 servo targets at $50\text{ Hz}$ using a minimum-jerk spline $\sigma(\tau) = 3\tau^2 - 2\tau^3$ so the motors don't snap discontinuously, steps MuJoCo, and serializes the resulting body state into `<observation>...</observation>`. Stripped of logging, the entire loop in [`src/harness.py`](https://github.com/Prasoon1207/microduck-harness/blob/main/src/harness.py) looks like this:

```python
STOP_SEQUENCES = ["</action_chunk>", "</done>"]

def run_harness_episode(env, llm, system_prompt, instruction, initial_snap, max_chunks=8):
    messages = [{"role": "user", "content": f"<goal>\n{instruction}\n</goal>\n\n{initial_snap.to_xml()}"}]

    for turn in range(1, max_chunks + 1):
        # 1. Generate until </action_chunk> or </done> is intercepted mid-stream
        gen = llm.generate_until_stop(system_prompt, messages, stop_sequences=STOP_SEQUENCES)
        messages.append({"role": "assistant", "content": gen.text})

        if "<done>" in gen.text and "<action_chunk>" not in gen.text:
            break

        # 2. Validate schema; let the model self-repair in-context rather than crashing physics
        try:
            waypoints = parse_action_chunk( extract_tag(gen.text, "action_chunk") )
        except Exception as exc:
            messages.append({"role": "user", "content": f"<harness_error>{exc}</harness_error>"})
            continue

        # 3. Step 50 Hz MuJoCo servo splines & append ground-truth <observation>
        snap = env.step_chunk(waypoints, abort_on_fall=True)
        if snap.fallen:
            break
        messages.append({"role": "user", "content": snap.to_xml()})
```

Notice the `except` branch. In `bash` agents, a syntax error prints `stderr` back to the model so it can fix its flags on the next turn. Doing the exact same thing with `<harness_error>`—catching an invented joint name like `left_wing_flap` before it ever touches `data.ctrl`—gives you schema self-repair for free without a single line of retry middleware.

---

## Four places where physics punishes language priors

In software, if your mental model of an API is slightly off, a stack trace tells you which argument you got wrong. In rigid-body mechanics, if your mental model of a robot's morphology is slightly off, the robot is lying sideways on the floor $600\text{ ms}$ later and the telemetry just says `fallen: true`.

Trying to drive MicroDuck's 14 joints directly—without hiding behind a pre-trained RL walking policy—immediately surfaced four physical traps that were invisible until we inspected the MJCF and joint Jacobians.

### 1. The upstream `kp = 0.55` firmware gap

On our very first test, we reset MicroDuck to its official `STAND` keyframe, commanded the exact `STAND` joint angles, and watched the duck faceplant in $0.7\text{ s}$ without moving a muscle.

Inspecting `robot_allcollisions.xml` explained why: every actuator in the upstream XML ships with `<general kp="0.55" forcerange="-0.96 0.96"/>`. In Pollen's RL training repo (`mjlab`), Python overrides MuJoCo's default gain at runtime with a custom BAM firmware model of the Dynamixel XL330-M288 servo. Left at the placeholder $k_p = 0.55\text{ N}\cdot\text{m/rad}$, a $15^\circ$ posture error produces only $0.14\text{ N}\cdot\text{m}$—barely a seventh of the XL330's $0.96\text{ N}\cdot\text{m}$ stall torque! Setting $k_p = 3.2\text{ N}\cdot\text{m/rad}$ (which reaches the hardware $\pm 0.96\text{ N}\cdot\text{m}$ clamp at $\sim 17^\circ$ deflection while strictly keeping `forcerange="-0.96 0.96"`) immediately gave us realistic servo compliance and a rock-solid `STAND`.

### 2. CAD servo-horn mirroring and opposite pitch axes

Ask any frontier LLM to make a biped crouch without documenting the CAD coordinate frames, and its human prior will confidently emit identical angles for both legs: `left_knee: +1.1, right_knee: +1.1`.

On real hardware—and in CAD exports derived directly from Onshape assemblies—left and right leg servos are physically mounted as mirror images. Querying `data.xaxis` in MuJoCo showed that `left_hip_pitch`, `left_knee`, and `left_ankle` all have **opposite signs** from their `right_*` counterparts (`STAND` sits at `left_hip_pitch = -0.458`, `right_hip_pitch = +0.458`). Even better: `neck_pitch` rotates around world $-Y$ (negative pitches the neck down), whereas `head_pitch` rotates around world $+Y$ (positive pitches the beak down).

Here is what happens in $0.60\text{ s}$ when you withhold those sign conventions from the system contract (`raw_undocumented` ablation) and command symmetric leg joints—one leg flexes while the other snaps backward into its mechanical stop:

<div id="md-widget-blind_sym" class="md-harness-widget" style="border:1px solid #e2e6ea;border-radius:6px;padding:12px;margin:18px 0;background:#fafbfc;">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
    <span style="font-weight:700;font-size:13.5px;">Ablation 1: Raw Undocumented Joints (Human-Symmetry Prior Crashes in 0.60s)</span>
    <span style="background:#fce8e6;color:#c5221f;font-size:11.5px;font-weight:700;padding:2px 8px;border-radius:10px;">FAIL / BOUNDARY: fell=True, min_beak_z=0.050m (goal &lt;=0.095m), final_beak_z=0.050m</span>
  </div>
  <video class="md-vid" src="../images/microduck-harness/deep_bow_blind_symmetry.mp4" controls loop muted playsinline style="width:100%;border-radius:4px;background:#111;display:block;margin-bottom:8px;"></video>
  <div style="font-size:12px;color:#555;margin-bottom:6px;">
    <b>Intercepted Token Stream</b> <span class="meta">(left camera: 3/4 view &bull; right camera: sagittal CoM vs. foot support profile; click any turn to seek video)</span>
  </div>
  <div class="md-trace-box" style="max-height:230px;overflow-y:auto;border:1px solid #e6e9ec;border-radius:4px;background:#ffffff;padding:8px;">
    <div class="md-turn" data-start="0.0" data-end="0.08"><div class="md-turn-hdr"><span>Turn 0 &bull; Initial Plant State</span><span>t = 0.00s</span></div><pre class="md-obs">&lt;observation step=&quot;0&quot; sim_time=&quot;0.00s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [0.002, -0.000, 0.116]
  trunk_rpy_deg: [roll=-0.0, pitch=1.6, yaw=-0.0]
  fallen: false
  feet_grounded: [left=true, right=true]
  com_xyz_m: [0.003, -0.000, 0.138]
  support_x_span_m: [-0.019, 0.033] (toe_margin=+0.030m, heel_margin=+0.022m -&gt; STABLE_CENTERED)
  mouth_tip_xyz_m: [0.074, -0.000, 0.218]
  joints_rad: {left_hip_yaw: -0.000, left_hip_roll: -0.083, left_hip_pitch: -0.459, left_knee: +0.017, left_ankle: +0.448, neck_pitch: +0.351, head_pitch: +0.359, head_yaw: +0.000, head_roll: +0.000, right_hip_yaw: +0.000, right_hip_roll: +0.083, right_hip_pitch: +0.459, right_knee: -0.017, right_ankle: -0.448}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="0.04" data-end="0.6"><div class="md-turn-hdr"><span>Turn 1 &bull; FALLEN</span><span>0.04s &ndash; 0.60s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> Ablation without CAD servo-mirroring rules: applying identical signs to left and right leg joints.</div><pre class="md-act">&lt;action_chunk&gt;
[
  {
    &quot;dt&quot;: 0.6,
    &quot;joints&quot;: {
      &quot;left_knee&quot;: 1.1,
      &quot;right_knee&quot;: 1.1,
      &quot;left_hip_pitch&quot;: -0.8,
      &quot;right_hip_pitch&quot;: -0.8
    }
  }
]
&lt;/action_chunk&gt;  &larr; STOP intercepted</pre><pre class="md-obs">&lt;observation step=&quot;1&quot; sim_time=&quot;0.60s&quot; status=&quot;ABORTED_FALL&quot;&gt;
  trunk_pos_m: [-0.037, -0.046, 0.046]
  trunk_rpy_deg: [roll=-96.2, pitch=-13.7, yaw=135.0]
  fallen: true
  feet_grounded: [left=true, right=false]
  body_floor_contacts: [&#x27;jaw_soft&#x27;]
  com_xyz_m: [-0.056, -0.069, 0.043]
  support_x_span_m: [-0.057, -0.007] (toe_margin=+0.049m, heel_margin=+0.001m -&gt; FALLEN)
  mouth_tip_xyz_m: [-0.159, -0.071, 0.050]
  joints_rad: {left_hip_yaw: +0.009, left_hip_roll: -0.119, left_hip_pitch: -0.709, left_knee: +0.874, left_ankle: +0.458, neck_pitch: +0.362, head_pitch: +0.333, head_yaw: +0.010, head_roll: +0.019, right_hip_yaw: -0.002, right_hip_roll: +0.088, right_hip_pitch: -0.569, right_knee: +0.900, right_ankle: -0.452}
&lt;/observation&gt;</pre></div>
  </div>
  <script>
  (function() {
    var root = document.getElementById("md-widget-blind_sym");
    if (!root) return;
    var vid = root.querySelector(".md-vid");
    var turns = Array.prototype.slice.call(root.querySelectorAll(".md-turn"));
    turns.forEach(function(el) {
      el.style.cssText = "padding:7px 9px;margin-bottom:7px;border-left:3px solid #d0d7de;border-radius:3px;background:#f8f9fb;cursor:pointer;transition:background 0.15s,border-color 0.15s;";
      el.addEventListener("click", function() {
        vid.currentTime = parseFloat(el.getAttribute("data-start")) || 0;
        vid.play();
      });
    });
    vid.addEventListener("timeupdate", function() {
      var t = vid.currentTime;
      turns.forEach(function(el) {
        var s = parseFloat(el.getAttribute("data-start"));
        var e = parseFloat(el.getAttribute("data-end"));
        var active = (t >= s && t <= e + 0.08);
        el.style.borderLeftColor = active ? "#1772d0" : "#d0d7de";
        el.style.background = active ? "#eef5fc" : "#f8f9fb";
      });
    });
  })();
  </script>
</div>

### 3. Avian backward-hock geometry ($q_{\text{hip}} - q_{\text{knee}} + q_{\text{ankle}} = 0$)

Even after mirroring left and right signs, MicroDuck is a _bird_, not a miniature humanoid. Its knee is an avian hock positioned $18\text{ mm}$ behind the hip, and its world rotation axis ($-Y$) is opposite to both `left_hip_pitch` ($+Y$) and `left_ankle` ($+Y$).

Writing down the planar 3-link pitch angles from trunk to thigh, shin, and foot makes the constraint completely transparent:

$$\theta_{\text{thigh}} = \theta_{\text{trunk}} + q_{\text{hip}}, \qquad \theta_{\text{shin}} = \theta_{\text{trunk}} + q_{\text{hip}} - q_{\text{knee}}, \qquad \theta_{\text{foot}} = \theta_{\text{trunk}} + q_{\text{hip}} - q_{\text{knee}} + q_{\text{ankle}}$$

If you want both orange soles to stay flat on the ground ($\Delta\theta_{\text{foot}} = 0$) while keeping the trunk upright ($\Delta\theta_{\text{trunk}} = 0$), any leg motion must live on the hyperplane:

$$q_{\text{left\_hip}} - q_{\text{left\_knee}} + q_{\text{left\_ankle}} \approx 0$$

Adding $+\delta$ to both `left_hip_pitch` and `left_ankle` while adding $+2\delta$ to `left_knee` cancels out to $\delta - 2\delta + \delta = 0$, lowering the trunk straight down like an elevator with zero pitch! Here is that pure $\delta = 0.66\text{ rad}$ flat-footed squat (`sit_and_stand`) dropping the trunk to $z = 0.074\text{ m}$ and standing cleanly back up—watch the emerald Center-of-Mass (CoM) puck between the feet stay dead-center throughout:

<div id="md-widget-sit_ok" class="md-harness-widget" style="border:1px solid #e2e6ea;border-radius:6px;padding:12px;margin:18px 0;background:#fafbfc;">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
    <span style="font-weight:700;font-size:13.5px;">Flat-Footed Avian Squat &amp; Recovery (q_hip - q_knee + q_ankle = 0)</span>
    <span style="background:#e6f4ea;color:#137333;font-size:11.5px;font-weight:700;padding:2px 8px;border-radius:10px;">PASS: fell=False, min_trunk_z=0.074m (goal &lt;=0.088m), final_trunk_z=0.116m (goal &gt;=0.110m)</span>
  </div>
  <video class="md-vid" src="../images/microduck-harness/sit_and_stand.mp4" controls loop muted playsinline style="width:100%;border-radius:4px;background:#111;display:block;margin-bottom:8px;"></video>
  <div style="font-size:12px;color:#555;margin-bottom:6px;">
    <b>Intercepted Token Stream</b> <span class="meta">(left camera: 3/4 view &bull; right camera: sagittal CoM vs. foot support profile; click any turn to seek video)</span>
  </div>
  <div class="md-trace-box" style="max-height:230px;overflow-y:auto;border:1px solid #e6e9ec;border-radius:4px;background:#ffffff;padding:8px;">
    <div class="md-turn" data-start="0.0" data-end="0.08"><div class="md-turn-hdr"><span>Turn 0 &bull; Initial Plant State</span><span>t = 0.00s</span></div><pre class="md-obs">&lt;observation step=&quot;0&quot; sim_time=&quot;0.00s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [0.002, -0.000, 0.116]
  trunk_rpy_deg: [roll=-0.0, pitch=1.6, yaw=-0.0]
  fallen: false
  feet_grounded: [left=true, right=true]
  com_xyz_m: [0.003, -0.000, 0.138]
  support_x_span_m: [-0.019, 0.033] (toe_margin=+0.030m, heel_margin=+0.022m -&gt; STABLE_CENTERED)
  mouth_tip_xyz_m: [0.074, -0.000, 0.218]
  joints_rad: {left_hip_yaw: -0.000, left_hip_roll: -0.083, left_hip_pitch: -0.459, left_knee: +0.017, left_ankle: +0.448, neck_pitch: +0.351, head_pitch: +0.359, head_yaw: +0.000, head_roll: +0.000, right_hip_yaw: +0.000, right_hip_roll: +0.083, right_hip_pitch: +0.459, right_knee: -0.017, right_ankle: -0.448}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="0.04" data-end="1.08"><div class="md-turn-hdr"><span>Turn 1 &bull; STABLE_CENTERED</span><span>0.04s &ndash; 1.08s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> Starting at trunk_z=0.116m. Using the avian 3-link flat-foot squat invariant (left_hip=-0.458+δ, left_knee=+2δ, left_ankle=+0.453+δ; mirrored on right) to lower trunk_z straight down to ~0.075m (&lt;=0.088m) with zero pitch/roll.</div><pre class="md-act">&lt;action_chunk&gt;
[
  {
    &quot;dt&quot;: 0.5,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.087,
      &quot;right_hip_roll&quot;: 0.087,
      &quot;left_hip_pitch&quot;: -0.058,
      &quot;right_hip_pitch&quot;: 0.058,
      &quot;left_knee&quot;: 0.8,
      &quot;right_knee&quot;: -0.8,
      &quot;left_ankle&quot;: 0.853,
      &quot;right_ankle&quot;: -0.853,
      &quot;neck_pitch&quot;: 0.3,
      &quot;head_pitch&quot;: 0.45
    }
  },
  {
    &quot;dt&quot;: 0.6,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.087,
      &quot;right_hip_roll&quot;: 0.087,
      &quot;left_hip_pitch&quot;: 0.202,
      &quot;right_hip_pitch&quot;: -0.202,
      &quot;left_knee&quot;: 1.32,
      &quot;right_knee&quot;: -1.32,
      &quot;left_ankle&quot;: 1.113,
      &quot;right_ankle&quot;: -1.113,
      &quot;neck_pitch&quot;: 0.25,
      &quot;head_pitch&quot;: 0.5
    }
  }
]
&lt;/action_chunk&gt;  &larr; STOP intercepted</pre><pre class="md-obs">&lt;observation step=&quot;1&quot; sim_time=&quot;1.10s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [0.001, -0.000, 0.074]
  trunk_rpy_deg: [roll=0.0, pitch=4.4, yaw=-0.1]
  fallen: false
  feet_grounded: [left=true, right=true]
  com_xyz_m: [0.008, -0.000, 0.102]
  support_x_span_m: [-0.019, 0.033] (toe_margin=+0.025m, heel_margin=+0.027m -&gt; STABLE_CENTERED)
  mouth_tip_xyz_m: [0.086, -0.000, 0.157]
  joints_rad: {left_hip_yaw: -0.000, left_hip_roll: -0.081, left_hip_pitch: +0.190, left_knee: +1.370, left_ankle: +1.102, neck_pitch: +0.237, head_pitch: +0.518, head_yaw: +0.000, head_roll: +0.001, right_hip_yaw: +0.000, right_hip_roll: +0.081, right_hip_pitch: -0.190, right_knee: -1.370, right_ankle: -1.102}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="1.12" data-end="2.52"><div class="md-turn-hdr"><span>Turn 2 &bull; STABLE_CENTERED</span><span>1.12s &ndash; 2.52s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> Deep seated crouch confirmed at trunk_z=0.074m &lt;= 0.088m (toe_margin=+25.0mm). Pausing briefly, then extending symmetrically back to STAND.</div><pre class="md-act">&lt;action_chunk&gt;
[
  {
    &quot;dt&quot;: 0.25,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.087,
      &quot;right_hip_roll&quot;: 0.087,
      &quot;left_hip_pitch&quot;: 0.202,
      &quot;right_hip_pitch&quot;: -0.202,
      &quot;left_knee&quot;: 1.32,
      &quot;right_knee&quot;: -1.32,
      &quot;left_ankle&quot;: 1.113,
      &quot;right_ankle&quot;: -1.113
    }
  },
  {
    &quot;dt&quot;: 0.55,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.087,
      &quot;right_hip_roll&quot;: 0.087,
      &quot;left_hip_pitch&quot;: -0.158,
      &quot;right_hip_pitch&quot;: 0.158,
      &quot;left_knee&quot;: 0.6,
      &quot;right_knee&quot;: -0.6,
      &quot;left_ankle&quot;: 0.753,
      &quot;right_ankle&quot;: -0.753
    }
  },
  {
    &quot;dt&quot;: 0.65,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.087,
      &quot;right_hip_roll&quot;: 0.087,
      &quot;left_hip_pitch&quot;: -0.458,
      &quot;right_hip_pitch&quot;: 0.458,
      &quot;left_knee&quot;: 0.0,
      &quot;right_knee&quot;: -0.0,
      &quot;left_ankle&quot;: 0.453,
      &quot;right_ankle&quot;: -0.453,
      &quot;neck_pitch&quot;: 0.349,
      &quot;head_pitch&quot;: 0.349,
      &quot;head_yaw&quot;: 0.0,
      &quot;head_roll&quot;: 0.0
    }
  }
]
&lt;/action_chunk&gt;  &larr; STOP intercepted</pre><pre class="md-obs">&lt;observation step=&quot;2&quot; sim_time=&quot;2.54s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [0.000, 0.000, 0.116]
  trunk_rpy_deg: [roll=-0.1, pitch=0.6, yaw=-0.1]
  fallen: false
  feet_grounded: [left=true, right=true]
  com_xyz_m: [0.001, 0.000, 0.138]
  support_x_span_m: [-0.019, 0.033] (toe_margin=+0.032m, heel_margin=+0.020m -&gt; STABLE_CENTERED)
  mouth_tip_xyz_m: [0.070, 0.000, 0.220]
  joints_rad: {left_hip_yaw: -0.001, left_hip_roll: -0.075, left_hip_pitch: -0.455, left_knee: +0.016, left_ankle: +0.456, neck_pitch: +0.355, head_pitch: +0.357, head_yaw: +0.000, head_roll: +0.001, right_hip_yaw: +0.001, right_hip_roll: +0.074, right_hip_pitch: +0.457, right_knee: -0.013, right_ankle: -0.454}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="2.52" data-end="2.57"><div class="md-turn-hdr"><span>Turn 3 &bull; STABLE_CENTERED</span><span>2.52s &ndash; 2.57s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> Standing height restored cleanly: trunk_z=0.116m &gt;= 0.110m, fallen=false.</div><div class="md-done"><b>&lt;done&gt;</b> Lowered smoothly into deep flat-footed squat (z=0.075m) and stood back up. <i>(STOP intercepted)</i></div></div>
  </div>
  <script>
  (function() {
    var root = document.getElementById("md-widget-sit_ok");
    if (!root) return;
    var vid = root.querySelector(".md-vid");
    var turns = Array.prototype.slice.call(root.querySelectorAll(".md-turn"));
    turns.forEach(function(el) {
      el.style.cssText = "padding:7px 9px;margin-bottom:7px;border-left:3px solid #d0d7de;border-radius:3px;background:#f8f9fb;cursor:pointer;transition:background 0.15s,border-color 0.15s;";
      el.addEventListener("click", function() {
        vid.currentTime = parseFloat(el.getAttribute("data-start")) || 0;
        vid.play();
      });
    });
    vid.addEventListener("timeupdate", function() {
      var t = vid.currentTime;
      turns.forEach(function(el) {
        var s = parseFloat(el.getAttribute("data-start"));
        var e = parseFloat(el.getAttribute("data-end"));
        var active = (t >= s && t <= e + 0.08);
        el.style.borderLeftColor = active ? "#1772d0" : "#d0d7de";
        el.style.background = active ? "#eef5fc" : "#f8f9fb";
      });
    });
  })();
  </script>
</div>

### 4. The $189\text{ g}$ head over a $30\text{ mm}$ foot

Squatting in place is symmetric; bowing or pecking a low target in front of the robot is not. When we summed the inertial masses in `robot_allcollisions.xml`, we found my favorite physical quirk of MicroDuck: **its oversized head assembly weighs $189\text{ g}$ out of $780\text{ g}$ total body mass ($24.2\%$)**, while its flat foot sole spans barely **$30\text{ mm}$** from heel to toe!

If you simply pitch the neck and beak forward to peck a berry, that $189\text{ g}$ cantilevered mass drags the whole-body CoM right past the $+20\text{ mm}$ toe edge. To stay balanced, you need a second degree of freedom inside our flat-foot hyperplane: subtracting $-\beta$ from `left_hip_pitch` while adding $+\beta$ to `left_ankle` still preserves $(-\beta) - 0 + (+\beta) = 0$ (both soles flat, trunk upright!), but tilts both shins backward to translate the pelvis $-X$ as a counterweight:

$$q_{\text{left\_hip}} = -0.458 + \delta - \beta, \qquad q_{\text{left\_knee}} = 2\delta, \qquad q_{\text{left\_ankle}} = +0.453 + \delta + \beta$$

And there is a catch on the way _up_, too: during recovery back to `STAND`, $\beta$ has to scale down **in lockstep** with retracting the head. On an early run, we retracted the heavy head first while keeping $\beta > 0$ for an extra $0.4\text{ s}$—with no forward head weight left to counter-balance, the backward pelvic offset promptly flipped the duck over its heels.

---

## Closed-loop 3D berry pecking vs. open-loop faceplanting

To test genuine closed-loop perception-action over text, we placed a red berry on a stem at $[0.046, 0.018, 0.074]\text{ m}$—$14.4\text{ cm}$ below MicroDuck's standing beak height and offset to its left—requiring the beak tip (`mouth_tip`) to come within $\le 2.0\text{ cm}$ without toppling, then recover to an upright stand.

First, look at the **open-loop ablation** (`open_loop_naive`), where CoM margin telemetry and pelvic pullback are removed and the policy lunges directly toward the berry. Watch the floor puck turn crimson as the CoM shoots past the toes and the heels peel off the ground:

<div id="md-widget-peck_fail" class="md-harness-widget" style="border:1px solid #e2e6ea;border-radius:6px;padding:12px;margin:18px 0;background:#fafbfc;">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
    <span style="font-weight:700;font-size:13.5px;">Ablation 2: Open-Loop Lunge Without Pelvic CoM Counter-Balance</span>
    <span style="background:#fce8e6;color:#c5221f;font-size:11.5px;font-weight:700;padding:2px 8px;border-radius:10px;">FAIL / BOUNDARY: fell=True, min_beak_dist=3.7cm (goal &lt;=2.0cm), final_trunk_z=0.102m</span>
  </div>
  <video class="md-vid" src="../images/microduck-harness/peck_target_naive_openloop.mp4" controls loop muted playsinline style="width:100%;border-radius:4px;background:#111;display:block;margin-bottom:8px;"></video>
  <div style="font-size:12px;color:#555;margin-bottom:6px;">
    <b>Intercepted Token Stream</b> <span class="meta">(left camera: 3/4 view &bull; right camera: sagittal CoM vs. foot support profile; click any turn to seek video)</span>
  </div>
  <div class="md-trace-box" style="max-height:230px;overflow-y:auto;border:1px solid #e6e9ec;border-radius:4px;background:#ffffff;padding:8px;">
    <div class="md-turn" data-start="0.0" data-end="0.08"><div class="md-turn-hdr"><span>Turn 0 &bull; Initial Plant State</span><span>t = 0.00s</span></div><pre class="md-obs">&lt;observation step=&quot;0&quot; sim_time=&quot;0.00s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [0.002, -0.000, 0.116]
  trunk_rpy_deg: [roll=-0.0, pitch=1.6, yaw=-0.0]
  fallen: false
  feet_grounded: [left=true, right=true]
  mouth_tip_xyz_m: [0.074, -0.000, 0.218]
  target_xyz_m: [0.046, 0.018, 0.074] (delta_xyz=[-0.028, +0.018, -0.144]m, dist=0.148m, best_so_far=0.148m)
  joints_rad: {left_hip_yaw: -0.000, left_hip_roll: -0.083, left_hip_pitch: -0.459, left_knee: +0.017, left_ankle: +0.448, neck_pitch: +0.351, head_pitch: +0.359, head_yaw: +0.000, head_roll: +0.000, right_hip_yaw: +0.000, right_hip_roll: +0.083, right_hip_pitch: +0.459, right_knee: -0.017, right_ankle: -0.448}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="0.04" data-end="0.68"><div class="md-turn-hdr"><span>Turn 1 &bull; FALLEN</span><span>0.04s &ndash; 0.68s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> Naive open-loop lunge toward berry without pelvic CoM pullback: pitching neck_pitch=-1.15, head_pitch=+1.40, hip_pitch=∓0.75.</div><pre class="md-act">&lt;action_chunk&gt;
[
  {
    &quot;dt&quot;: 0.65,
    &quot;joints&quot;: {
      &quot;left_hip_pitch&quot;: -0.75,
      &quot;right_hip_pitch&quot;: 0.75,
      &quot;neck_pitch&quot;: -1.15,
      &quot;head_pitch&quot;: 1.4,
      &quot;head_yaw&quot;: 0.25
    }
  }
]
&lt;/action_chunk&gt;  &larr; STOP intercepted</pre><pre class="md-obs">&lt;observation step=&quot;1&quot; sim_time=&quot;0.70s&quot; status=&quot;ABORTED_FALL&quot;&gt;
  trunk_pos_m: [0.088, 0.001, 0.102]
  trunk_rpy_deg: [roll=-1.0, pitch=58.8, yaw=-0.2]
  fallen: true
  feet_grounded: [left=true, right=true]
  body_floor_contacts: [&#x27;jaw_soft&#x27;]
  mouth_tip_xyz_m: [0.109, 0.015, 0.064]
  target_xyz_m: [0.046, 0.018, 0.074] (delta_xyz=[-0.063, +0.003, +0.010]m, dist=0.064m, best_so_far=0.037m)
  joints_rad: {left_hip_yaw: +0.004, left_hip_roll: -0.086, left_hip_pitch: -0.748, left_knee: +0.037, left_ankle: +0.424, neck_pitch: -1.083, head_pitch: +1.327, head_yaw: +0.235, head_roll: -0.004, right_hip_yaw: -0.007, right_hip_roll: +0.087, right_hip_pitch: +0.761, right_knee: -0.044, right_ankle: -0.421}
&lt;/observation&gt;</pre></div>
  </div>
  <script>
  (function() {
    var root = document.getElementById("md-widget-peck_fail");
    if (!root) return;
    var vid = root.querySelector(".md-vid");
    var turns = Array.prototype.slice.call(root.querySelectorAll(".md-turn"));
    turns.forEach(function(el) {
      el.style.cssText = "padding:7px 9px;margin-bottom:7px;border-left:3px solid #d0d7de;border-radius:3px;background:#f8f9fb;cursor:pointer;transition:background 0.15s,border-color 0.15s;";
      el.addEventListener("click", function() {
        vid.currentTime = parseFloat(el.getAttribute("data-start")) || 0;
        vid.play();
      });
    });
    vid.addEventListener("timeupdate", function() {
      var t = vid.currentTime;
      turns.forEach(function(el) {
        var s = parseFloat(el.getAttribute("data-start"));
        var e = parseFloat(el.getAttribute("data-end"));
        var active = (t >= s && t <= e + 0.08);
        el.style.borderLeftColor = active ? "#1772d0" : "#d0d7de";
        el.style.background = active ? "#eef5fc" : "#f8f9fb";
      });
    });
  })();
  </script>
</div>

Now compare the **closed-loop harness** (`peck_target`) when `<observation>` exposes whole-body `com_xyz_m`, grounded sole `toe_margin` / `heel_margin` (computed from foot sole mesh vertices within $4\text{ mm}$ of the floor so single-edge GJK contact flicker doesn't corrupt the support polygon), and residual 3D target error `delta_xyz`:

- **Turn 1 ($0.04\text{--}0.84\text{ s}$):** Lowers into a cautious counter-balanced squat ($\delta = 0.46, \beta = 0.20$), bringing the beak to $3.4\text{ cm}$ from the berry while verifying `toe_margin = +17.0 mm (STABLE_CENTERED)`.
- **Turn 2 ($0.88\text{--}1.68\text{ s}$):** Reads the live residual `delta_xyz = [-0.015, +0.006, -0.030] m` from `<observation>`, updates `head_yaw`, `neck_pitch`, and `head_pitch` via local Jacobian sensitivities while deepening to $\delta = 0.63, \beta = 0.25$, and kisses the berry at **$1.6\text{ cm}$** (`<= 2.0 cm`) with both soles flat.
- **Turn 3 ($1.72\text{--}3.20\text{ s}$):** Scales $\beta$ down in lockstep with head retraction (`0.25 -> 0.11 -> 0.00`) to stand cleanly back up at `trunk_z = 0.116 m` before emitting `<done>`.

<div id="md-widget-peck_ok" class="md-harness-widget" style="border:1px solid #e2e6ea;border-radius:6px;padding:12px;margin:18px 0;background:#fafbfc;">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
    <span style="font-weight:700;font-size:13.5px;">Closed-Loop Harness: 2-Stage 3D Berry Peck + CoM Counter-Balance</span>
    <span style="background:#e6f4ea;color:#137333;font-size:11.5px;font-weight:700;padding:2px 8px;border-radius:10px;">PASS: fell=False, min_beak_dist=1.6cm (goal &lt;=2.0cm), final_trunk_z=0.116m</span>
  </div>
  <video class="md-vid" src="../images/microduck-harness/peck_target.mp4" controls loop muted playsinline style="width:100%;border-radius:4px;background:#111;display:block;margin-bottom:8px;"></video>
  <div style="font-size:12px;color:#555;margin-bottom:6px;">
    <b>Intercepted Token Stream</b> <span class="meta">(left camera: 3/4 view &bull; right camera: sagittal CoM vs. foot support profile; click any turn to seek video)</span>
  </div>
  <div class="md-trace-box" style="max-height:230px;overflow-y:auto;border:1px solid #e6e9ec;border-radius:4px;background:#ffffff;padding:8px;">
    <div class="md-turn" data-start="0.0" data-end="0.08"><div class="md-turn-hdr"><span>Turn 0 &bull; Initial Plant State</span><span>t = 0.00s</span></div><pre class="md-obs">&lt;observation step=&quot;0&quot; sim_time=&quot;0.00s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [0.002, -0.000, 0.116]
  trunk_rpy_deg: [roll=-0.0, pitch=1.6, yaw=-0.0]
  fallen: false
  feet_grounded: [left=true, right=true]
  com_xyz_m: [0.003, -0.000, 0.138]
  support_x_span_m: [-0.019, 0.033] (toe_margin=+0.030m, heel_margin=+0.022m -&gt; STABLE_CENTERED)
  mouth_tip_xyz_m: [0.074, -0.000, 0.218]
  target_xyz_m: [0.046, 0.018, 0.074] (delta_xyz=[-0.028, +0.018, -0.144]m, dist=0.148m, best_so_far=0.148m)
  joints_rad: {left_hip_yaw: -0.000, left_hip_roll: -0.083, left_hip_pitch: -0.459, left_knee: +0.017, left_ankle: +0.448, neck_pitch: +0.351, head_pitch: +0.359, head_yaw: +0.000, head_roll: +0.000, right_hip_yaw: +0.000, right_hip_roll: +0.083, right_hip_pitch: +0.459, right_knee: -0.017, right_ankle: -0.448}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="0.04" data-end="0.84"><div class="md-turn-hdr"><span>Turn 1 &bull; STABLE_CENTERED</span><span>0.04s &ndash; 0.84s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> Berry at [0.046, 0.018, 0.074], beak at [0.074, -0.000, 0.218] (delta=[-0.028, +0.018, -0.144]m). Stage 1: lower into counter-balanced avian squat (δ=0.46, pelvic pullback β=+0.20) with initial yaw=+0.20 rad and neck_pitch=-0.26, head_pitch=+1.24 to bring beak near target while inspecting live CoM toe_margin.</div><pre class="md-act">&lt;action_chunk&gt;
[
  {
    &quot;dt&quot;: 0.85,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.087,
      &quot;right_hip_roll&quot;: 0.087,
      &quot;left_hip_pitch&quot;: -0.198,
      &quot;right_hip_pitch&quot;: 0.198,
      &quot;left_knee&quot;: 0.92,
      &quot;right_knee&quot;: -0.92,
      &quot;left_ankle&quot;: 1.113,
      &quot;right_ankle&quot;: -1.113,
      &quot;neck_pitch&quot;: -0.26,
      &quot;head_pitch&quot;: 1.24,
      &quot;head_yaw&quot;: 0.2
    }
  }
]
&lt;/action_chunk&gt;  &larr; STOP intercepted</pre><pre class="md-obs">&lt;observation step=&quot;1&quot; sim_time=&quot;0.84s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [-0.007, -0.000, 0.089]
  trunk_rpy_deg: [roll=-0.0, pitch=5.8, yaw=-0.0]
  fallen: false
  feet_grounded: [left=true, right=true]
  com_xyz_m: [0.016, 0.001, 0.097]
  support_x_span_m: [-0.019, 0.033] (toe_margin=+0.017m, heel_margin=+0.035m -&gt; STABLE_CENTERED)
  mouth_tip_xyz_m: [0.061, 0.012, 0.104]
  target_xyz_m: [0.046, 0.018, 0.074] (delta_xyz=[-0.015, +0.006, -0.030]m, dist=0.034m, best_so_far=0.034m)
  joints_rad: {left_hip_yaw: +0.004, left_hip_roll: -0.080, left_hip_pitch: -0.224, left_knee: +0.975, left_ankle: +1.098, neck_pitch: -0.304, head_pitch: +1.270, head_yaw: +0.198, head_roll: +0.000, right_hip_yaw: -0.004, right_hip_roll: +0.082, right_hip_pitch: +0.224, right_knee: -0.975, right_ankle: -1.098}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="0.88" data-end="1.68"><div class="md-turn-hdr"><span>Turn 2 &bull; STABLE_CENTERED</span><span>0.88s &ndash; 1.68s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> Closed-loop telemetry: beak=[0.061, 0.012, 0.104], residual delta=[-0.015, +0.006, -0.030]m (dist=3.4cm), toe_margin=+17.0mm. Refining IK from residual error: δ=0.63, β=0.25, neck_pitch-&gt;-0.24, head_pitch-&gt;+1.47, head_yaw-&gt;+0.29.</div><pre class="md-act">&lt;action_chunk&gt;
[
  {
    &quot;dt&quot;: 0.85,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.087,
      &quot;right_hip_roll&quot;: 0.087,
      &quot;left_hip_pitch&quot;: -0.078,
      &quot;right_hip_pitch&quot;: 0.078,
      &quot;left_knee&quot;: 1.26,
      &quot;right_knee&quot;: -1.26,
      &quot;left_ankle&quot;: 1.333,
      &quot;right_ankle&quot;: -1.333,
      &quot;neck_pitch&quot;: -0.236,
      &quot;head_pitch&quot;: 1.474,
      &quot;head_yaw&quot;: 0.294
    }
  }
]
&lt;/action_chunk&gt;  &larr; STOP intercepted</pre><pre class="md-obs">&lt;observation step=&quot;2&quot; sim_time=&quot;1.68s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [-0.007, -0.000, 0.076]
  trunk_rpy_deg: [roll=-0.1, pitch=6.1, yaw=-0.0]
  fallen: false
  feet_grounded: [left=true, right=true]
  com_xyz_m: [0.014, 0.001, 0.085]
  support_x_span_m: [-0.019, 0.033] (toe_margin=+0.019m, heel_margin=+0.033m -&gt; STABLE_CENTERED)
  mouth_tip_xyz_m: [0.048, 0.017, 0.090]
  target_xyz_m: [0.046, 0.018, 0.074] (delta_xyz=[-0.002, +0.001, -0.016]m, dist=0.016m, best_so_far=0.016m)
  joints_rad: {left_hip_yaw: +0.002, left_hip_roll: -0.080, left_hip_pitch: -0.103, left_knee: +1.317, left_ankle: +1.317, neck_pitch: -0.277, head_pitch: +1.498, head_yaw: +0.291, head_roll: -0.001, right_hip_yaw: -0.002, right_hip_roll: +0.081, right_hip_pitch: +0.104, right_knee: -1.316, right_ankle: -1.316}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="1.72" data-end="3.2"><div class="md-turn-hdr"><span>Turn 3 &bull; STABLE_CENTERED</span><span>1.72s &ndash; 3.20s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> Berry pecked cleanly! (best_so_far=1.6cm &lt;= 2.0cm, toe_margin=+19.0mm). Scaling pelvic pullback β down in lockstep with head retraction back to upright STAND.</div><pre class="md-act">&lt;action_chunk&gt;
[
  {
    &quot;dt&quot;: 0.7,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.087,
      &quot;right_hip_roll&quot;: 0.087,
      &quot;left_hip_pitch&quot;: -0.248,
      &quot;right_hip_pitch&quot;: 0.248,
      &quot;left_knee&quot;: 0.64,
      &quot;right_knee&quot;: -0.64,
      &quot;left_ankle&quot;: 0.883,
      &quot;right_ankle&quot;: -0.883,
      &quot;neck_pitch&quot;: 0.1,
      &quot;head_pitch&quot;: 0.75,
      &quot;head_yaw&quot;: 0.0
    }
  },
  {
    &quot;dt&quot;: 0.85,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.087,
      &quot;right_hip_roll&quot;: 0.087,
      &quot;left_hip_pitch&quot;: -0.458,
      &quot;right_hip_pitch&quot;: 0.458,
      &quot;left_knee&quot;: 0.0,
      &quot;right_knee&quot;: -0.0,
      &quot;left_ankle&quot;: 0.453,
      &quot;right_ankle&quot;: -0.453,
      &quot;neck_pitch&quot;: 0.349,
      &quot;head_pitch&quot;: 0.349,
      &quot;head_yaw&quot;: 0.0,
      &quot;head_roll&quot;: 0.0
    }
  }
]
&lt;/action_chunk&gt;  &larr; STOP intercepted</pre><pre class="md-obs">&lt;observation step=&quot;3&quot; sim_time=&quot;3.22s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [0.000, 0.000, 0.116]
  trunk_rpy_deg: [roll=-0.2, pitch=1.1, yaw=0.1]
  fallen: false
  feet_grounded: [left=true, right=true]
  com_xyz_m: [0.001, 0.000, 0.138]
  support_x_span_m: [-0.020, 0.032] (toe_margin=+0.031m, heel_margin=+0.021m -&gt; STABLE_CENTERED)
  mouth_tip_xyz_m: [0.071, 0.001, 0.219]
  target_xyz_m: [0.046, 0.018, 0.074] (delta_xyz=[-0.025, +0.017, -0.145]m, dist=0.148m, best_so_far=0.016m)
  joints_rad: {left_hip_yaw: -0.001, left_hip_roll: -0.076, left_hip_pitch: -0.455, left_knee: +0.019, left_ankle: +0.454, neck_pitch: +0.354, head_pitch: +0.357, head_yaw: -0.000, head_roll: +0.000, right_hip_yaw: +0.001, right_hip_roll: +0.073, right_hip_pitch: +0.457, right_knee: -0.016, right_ankle: -0.453}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="3.2" data-end="3.25"><div class="md-turn-hdr"><span>Turn 4 &bull; STABLE_CENTERED</span><span>3.20s &ndash; 3.25s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> Target berry pecked within 1.6cm and returned to upright STAND (trunk_z=0.116m).</div><div class="md-done"><b>&lt;done&gt;</b> Pecked 3D berry target (min_dist=1.6cm) via closed-loop CoM &amp; IK feedback and stood back up. <i>(STOP intercepted)</i></div></div>
  </div>
  <script>
  (function() {
    var root = document.getElementById("md-widget-peck_ok");
    if (!root) return;
    var vid = root.querySelector(".md-vid");
    var turns = Array.prototype.slice.call(root.querySelectorAll(".md-turn"));
    turns.forEach(function(el) {
      el.style.cssText = "padding:7px 9px;margin-bottom:7px;border-left:3px solid #d0d7de;border-radius:3px;background:#f8f9fb;cursor:pointer;transition:background 0.15s,border-color 0.15s;";
      el.addEventListener("click", function() {
        vid.currentTime = parseFloat(el.getAttribute("data-start")) || 0;
        vid.play();
      });
    });
    vid.addEventListener("timeupdate", function() {
      var t = vid.currentTime;
      turns.forEach(function(el) {
        var s = parseFloat(el.getAttribute("data-start"));
        var e = parseFloat(el.getAttribute("data-end"));
        var active = (t >= s && t <= e + 0.08);
        el.style.borderLeftColor = active ? "#1772d0" : "#d0d7de";
        el.style.background = active ? "#eef5fc" : "#f8f9fb";
      });
    });
  })();
  </script>
</div>

---

## Where zero-shot text-to-joint control breaks (`waddle_forward`)

Across our five-task progressive suite and two ablations, a sharp boundary emerges:

| Task / Experiment | Harness Configuration | Turns | Fell? | Key Physical Metric | Result |
| :--- | :--- | :---: | :---: | :--- | :---: |
| `look_and_nod` | Closed-Loop Harness | 3 | No | Yaw `[-0.73, +0.72] rad`, nod span `1.08 rad` | **PASS** |
| `deep_bow` | Closed-Loop Harness | 3 | No | `min_beak_z = 0.089 m` ($\le 0.095\text{ m}$), upright return | **PASS** |
| `sit_and_stand` | Closed-Loop Harness | 3 | No | `min_trunk_z = 0.074 m` ($\le 0.088\text{ m}$), `final_z = 0.116 m` | **PASS** |
| `peck_target` | Closed-Loop Harness | 4 | No | `min_beak_dist = 1.6 cm` ($\le 2.0\text{ cm}$), upright return | **PASS** |
| `waddle_forward` | Closed-Loop Harness | 2 | **Yes** | `max_upright_x = 0.2 cm` (topples on weight transfer) | **FAIL** |
| `peck_target` *(Ablation)* | No CoM Margin / Pullback | 1 | **Yes** | `min_beak_dist = 3.7 cm`, faceplants over toes at $0.70\text{ s}$ | **FAIL** |
| `deep_bow` *(Ablation)* | Undocumented CAD Signs | 1 | **Yes** | Asymmetric knee twist crashes at $0.60\text{ s}$ | **FAIL** |

Why do the first four tasks succeed cleanly with zero RL policies while `waddle_forward` faceplants on Turn 2? Watch the locomotion stress test first:

<div id="md-widget-waddle_fail" class="md-harness-widget" style="border:1px solid #e2e6ea;border-radius:6px;padding:12px;margin:18px 0;background:#fafbfc;">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
    <span style="font-weight:700;font-size:13.5px;">Timescale Stress Test: Zero-Shot Bipedal Walking at 0.4s Chunk Granularity</span>
    <span style="background:#fce8e6;color:#c5221f;font-size:11.5px;font-weight:700;padding:2px 8px;border-radius:10px;">FAIL / BOUNDARY: fell=True, max_upright_x=0.2cm, final_x=12.5cm (goal &gt;=15.0cm)</span>
  </div>
  <video class="md-vid" src="../images/microduck-harness/waddle_forward.mp4" controls loop muted playsinline style="width:100%;border-radius:4px;background:#111;display:block;margin-bottom:8px;"></video>
  <div style="font-size:12px;color:#555;margin-bottom:6px;">
    <b>Intercepted Token Stream</b> <span class="meta">(left camera: 3/4 view &bull; right camera: sagittal CoM vs. foot support profile; click any turn to seek video)</span>
  </div>
  <div class="md-trace-box" style="max-height:230px;overflow-y:auto;border:1px solid #e6e9ec;border-radius:4px;background:#ffffff;padding:8px;">
    <div class="md-turn" data-start="0.0" data-end="0.08"><div class="md-turn-hdr"><span>Turn 0 &bull; Initial Plant State</span><span>t = 0.00s</span></div><pre class="md-obs">&lt;observation step=&quot;0&quot; sim_time=&quot;0.00s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [0.002, -0.000, 0.116]
  trunk_rpy_deg: [roll=-0.0, pitch=1.6, yaw=-0.0]
  fallen: false
  feet_grounded: [left=true, right=true]
  com_xyz_m: [0.003, -0.000, 0.138]
  support_x_span_m: [-0.019, 0.033] (toe_margin=+0.030m, heel_margin=+0.022m -&gt; STABLE_CENTERED)
  mouth_tip_xyz_m: [0.074, -0.000, 0.218]
  joints_rad: {left_hip_yaw: -0.000, left_hip_roll: -0.083, left_hip_pitch: -0.459, left_knee: +0.017, left_ankle: +0.448, neck_pitch: +0.351, head_pitch: +0.359, head_yaw: +0.000, head_roll: +0.000, right_hip_yaw: +0.000, right_hip_roll: +0.083, right_hip_pitch: +0.459, right_knee: -0.017, right_ankle: -0.448}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="0.04" data-end="0.8"><div class="md-turn-hdr"><span>Turn 1 &bull; STABLE_CENTERED</span><span>0.04s &ndash; 0.80s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> Attempting quasi-static bipedal step at chunk timescale (~0.4s/waypoint): roll CoM toward left foot, flex right hock to lift right foot, and push forward.</div><pre class="md-act">&lt;action_chunk&gt;
[
  {
    &quot;dt&quot;: 0.4,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.26,
      &quot;right_hip_roll&quot;: -0.2,
      &quot;left_hip_pitch&quot;: -0.288,
      &quot;right_hip_pitch&quot;: 0.288,
      &quot;left_knee&quot;: 0.44,
      &quot;right_knee&quot;: -0.44,
      &quot;left_ankle&quot;: 0.723,
      &quot;right_ankle&quot;: -0.723
    }
  },
  {
    &quot;dt&quot;: 0.4,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: -0.26,
      &quot;right_hip_roll&quot;: -0.2,
      &quot;left_hip_pitch&quot;: -0.288,
      &quot;right_hip_pitch&quot;: 0.5,
      &quot;left_knee&quot;: 0.44,
      &quot;right_knee&quot;: -0.85,
      &quot;left_ankle&quot;: 0.52,
      &quot;right_ankle&quot;: -0.85
    }
  }
]
&lt;/action_chunk&gt;  &larr; STOP intercepted</pre><pre class="md-obs">&lt;observation step=&quot;1&quot; sim_time=&quot;0.80s&quot; status=&quot;OK&quot;&gt;
  trunk_pos_m: [-0.006, -0.011, 0.097]
  trunk_rpy_deg: [roll=17.1, pitch=14.2, yaw=-22.5]
  fallen: false
  feet_grounded: [left=true, right=true]
  com_xyz_m: [-0.002, -0.024, 0.120]
  support_x_span_m: [-0.032, 0.035] (toe_margin=+0.037m, heel_margin=+0.030m -&gt; STABLE_CENTERED)
  mouth_tip_xyz_m: [0.066, -0.074, 0.177]
  joints_rad: {left_hip_yaw: +0.002, left_hip_roll: -0.287, left_hip_pitch: -0.288, left_knee: +0.447, left_ankle: +0.516, neck_pitch: +0.344, head_pitch: +0.361, head_yaw: -0.004, head_roll: +0.000, right_hip_yaw: -0.006, right_hip_roll: -0.209, right_hip_pitch: +0.522, right_knee: -0.914, right_ankle: -0.859}
&lt;/observation&gt;</pre></div>
<div class="md-turn" data-start="0.84" data-end="1.36"><div class="md-turn-hdr"><span>Turn 2 &bull; FALLEN</span><span>0.84s &ndash; 1.36s</span></div><div class="md-thought"><b>&lt;thought&gt;</b> After step 1: trunk_x=-0.6cm, toe_margin=+37.0mm. Attempting weight transfer onto right foot and swinging left leg forward.</div><pre class="md-act">&lt;action_chunk&gt;
[
  {
    &quot;dt&quot;: 0.4,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: 0.2,
      &quot;right_hip_roll&quot;: 0.26,
      &quot;left_hip_pitch&quot;: -0.288,
      &quot;right_hip_pitch&quot;: 0.288,
      &quot;left_knee&quot;: 0.44,
      &quot;right_knee&quot;: -0.44,
      &quot;left_ankle&quot;: 0.723,
      &quot;right_ankle&quot;: -0.723
    }
  },
  {
    &quot;dt&quot;: 0.4,
    &quot;joints&quot;: {
      &quot;left_hip_yaw&quot;: 0.0,
      &quot;right_hip_yaw&quot;: 0.0,
      &quot;left_hip_roll&quot;: 0.2,
      &quot;right_hip_roll&quot;: 0.26,
      &quot;left_hip_pitch&quot;: -0.5,
      &quot;right_hip_pitch&quot;: 0.288,
      &quot;left_knee&quot;: 0.85,
      &quot;right_knee&quot;: -0.44,
      &quot;left_ankle&quot;: 0.85,
      &quot;right_ankle&quot;: -0.52
    }
  }
]
&lt;/action_chunk&gt;  &larr; STOP intercepted</pre><pre class="md-obs">&lt;observation step=&quot;2&quot; sim_time=&quot;1.36s&quot; status=&quot;ABORTED_FALL&quot;&gt;
  trunk_pos_m: [0.125, -0.020, 0.051]
  trunk_rpy_deg: [roll=-3.0, pitch=81.7, yaw=6.2]
  fallen: true
  feet_grounded: [left=true, right=true]
  body_floor_contacts: [&#x27;jaw_soft&#x27;]
  com_xyz_m: [0.148, -0.014, 0.054]
  support_x_span_m: [0.026, 0.040] (toe_margin=-0.109m, heel_margin=+0.123m -&gt; FALLEN)
  mouth_tip_xyz_m: [0.238, -0.002, -0.000]
  joints_rad: {left_hip_yaw: +0.002, left_hip_roll: +0.203, left_hip_pitch: -0.278, left_knee: +0.447, left_ankle: +0.717, neck_pitch: +0.365, head_pitch: +0.328, head_yaw: +0.008, head_roll: +0.000, right_hip_yaw: +0.004, right_hip_roll: +0.261, right_hip_pitch: +0.273, right_knee: -0.434, right_ankle: -0.724}
&lt;/observation&gt;</pre></div>
  </div>
  <script>
  (function() {
    var root = document.getElementById("md-widget-waddle_fail");
    if (!root) return;
    var vid = root.querySelector(".md-vid");
    var turns = Array.prototype.slice.call(root.querySelectorAll(".md-turn"));
    turns.forEach(function(el) {
      el.style.cssText = "padding:7px 9px;margin-bottom:7px;border-left:3px solid #d0d7de;border-radius:3px;background:#f8f9fb;cursor:pointer;transition:background 0.15s,border-color 0.15s;";
      el.addEventListener("click", function() {
        vid.currentTime = parseFloat(el.getAttribute("data-start")) || 0;
        vid.play();
      });
    });
    vid.addEventListener("timeupdate", function() {
      var t = vid.currentTime;
      turns.forEach(function(el) {
        var s = parseFloat(el.getAttribute("data-start"));
        var e = parseFloat(el.getAttribute("data-end"));
        var active = (t >= s && t <= e + 0.08);
        el.style.borderLeftColor = active ? "#1772d0" : "#d0d7de";
        el.style.background = active ? "#eef5fc" : "#f8f9fb";
      });
    });
  })();
  </script>
</div>

The failure here has nothing to do with prompt engineering and everything to do with **characteristic timescales**. As long as both feet remain planted on the floor, balancing MicroDuck is a _quasi-static_ problem: keep the CoM inside the $30\text{ mm}$ support polygon and $k_p = 3.2\text{ N}\cdot\text{m/rad}$ servo stiffness handles small disturbances passively.

The moment you lift one foot to take a step, a $13.8\text{ cm}$ tall biped becomes an underactuated inverted pendulum whose unstable falling time constant is:

$$\tau_{\text{fall}} \sim \sqrt{\frac{h_{\text{CoM}}}{g}} \approx \sqrt{\frac{0.138}{9.81}} \approx 0.12\text{ s} \quad (\sim 8.4\text{ Hz})$$

An autoregressive text harness emitting open-loop $0.4\text{--}0.8\text{ s}$ servo chunks—especially once you add $300\text{--}1500\text{ ms}$ of real cloud token latency—is literally trying to balance a broomstick on its palm while closing its eyes for half a second at a time. By the time `<observation>` arrives to report that the roll angle drifted during single-leg swing, gravity has already integrated $4\tau_{\text{fall}}$ of exponential divergence.

And _that_—without a single marketing diagram—is why modern embodied AI splits into two timescales: a **System 2** harness (or slow VLA backbone) operating at $1\text{--}5\text{ Hz}$ over semantic goals, balance margins, and spatial coordinates, riding on top of a **System 1** $50\text{--}500\text{ Hz}$ policy (an RL ONNX controller like `microduck_rl`, whole-body MPC, or an on-policy distilled fast network) that closes the ankle and hip-roll feedback loop inside every $20\text{ ms}$ tick.

---

## Conclusion

Building a robotics harness from scratch in ~140 lines of Python is a wonderfully clarifying exercise. You quickly realize that the "harness" itself—stop-token interception, schema validation, physics stepping, and XML continuation—is the easy, clean, deterministic $5\%$ of the problem.

All the real leverage lives in two places: **giving the model faithful priors and state representations** (documented joint frames, whole-body CoM margins rather than raw quaternions alone), and **respecting the physical bandwidth boundary** between slow symbolic deliberation and fast dynamical stabilization. Trying to make a $2\text{ Hz}$ token stream do a $50\text{ Hz}$ spinal cord's job is just another form of distributional mismatch—except in MuJoCo, gravity grades the mismatch in half a second.

## P.S.
The standalone MuJoCo harness, benchmark tasks, and provider-agnostic stop-sequence client (`OpenAI`, `Gemini`, `Anthropic`, local `vLLM`/`Ollama`) are open-sourced at [`github.com/Prasoon1207/microduck-harness`](https://github.com/Prasoon1207/microduck-harness). If you want to tinker with MicroDuck or argue about embodied world models and System-2-to-System-1 distillation over coffee (or tea), ping me on [Twitter](https://twitter.com/PRASNLP) or [email](mailto:prasoonbajpai786@gmail.com).
