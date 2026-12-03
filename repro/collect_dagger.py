"""DAgger for R4: the policy drives, the scripted planner labels every step.

    python /repro/collect_dagger.py --checkpoint outputs/r4_pi05/checkpoints/070000/pretrained_model \
        --dataset-root datasets/lerobot/r4c --episodes 200 --out datasets/r4d_1
    # then: export_dataset.py --keep-failures --stride 3, merge with r4c, fine-tune

Each control step records (the state the policy put the arm in, the planner's command
from there). The policy's own command is what gets executed, except where it strays:
every --window steps the policy's window is compared with what the planner would have
done from the same start (both simulated from one snapshot). If the tool ends more than
--deviation apart, or the policy knocked/toppled/took a wrong piece, the window is
rewound and the planner drives --takeover steps instead; labels stay the planner's
throughout. Frames from rewound windows are dropped.

The planner is upstream's expert (env.execute), run ahead in a copy of the scene and
then followed: its commands are kept with the tool/piece/gripper state they were issued
at, and a label is the command issued where the expert's state matched the current one.
upstream's expert is open loop (from any state it starts over at "open the jaws, go to
transit height"), so asking it afresh every step would tell a policy halfway down onto
the piece to go back up, and drop a held piece. It is re-run only when the named piece
is no longer where the plan has it (the policy nudged it).
"""
import argparse
import json
import os
import random
import sys
import time

import mujoco
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect_balanced  # noqa: F401,E402  (patches MoveSampler.sample: pawn..queen in turn, no king)
from hold_out_moves import held_out  # noqa: E402
from chess_sim import (AppearanceConfig, ChessSimEnv, ControlConfig, EnvConfig,  # noqa: E402
                       EpisodeRecorder, LeRobotPolicy, LeRobotPolicyConfig, MoveSampler,
                       RecorderConfig)
from chess_sim.config import FIXED_CAMERAS  # noqa: E402

LIFTED = 0.003      # m above the piece's resting height: the piece is held
BACK, AHEAD = 10, 60  # control steps of the plan searched around the last match
ON_TRACK = 0.005    # m (tool) and rad/10 (gripper): close enough to the plan's next step to play it
REPLAN = 0.005      # m the named piece may sit off the plan's position before re-planning
GRIP_WEIGHT = 0.1   # m per rad of gripper angle in the state distance
MAX_STEP = 0.05     # rad per control step a label may move the arm command (a far-off state is
                    # pulled back gradually; on the plan the expert's own steps are far smaller)


class Planner:
    """upstream's expert, followed from wherever the arm is."""

    def __init__(self, env, task):
        self.env, self.task = env, task
        self.slot = env._slot_for(task)
        self.rest_z = env.piece_position(self.slot)[2]
        self.tol = env.config.tolerances
        self.replans, self.phase = -1, None
        self._plan()

    def _plan(self):
        """Run the expert from the current state in a copy of the scene and keep its commands."""
        env = self.env
        snap = snapshot(env)
        mirror = (dict(env._square_slot), env.position.copy(), list(env._captured))
        rows = []

        def keep(action):
            rows.append((np.array(action), tool_site(env), env.piece_position(self.slot),
                         env.arm_joint_positions().copy()))
        result = env.execute(self.task, on_step=keep)
        restore(env, snap)
        env._square_slot, env.position, env._captured = mirror   # execute() commits a success
        self.ok = bool(result.success) and len(rows) > 0
        self.reason = None if self.ok else str(result.reason)
        self.cmds = np.array([r[0] for r in rows]) if rows else np.zeros((0, 6))
        self.tools = np.array([r[1] for r in rows]) if rows else np.zeros((0, 3))
        self.pieces = np.array([r[2] for r in rows]) if rows else np.zeros((0, 3))
        self.joints = np.array([r[3] for r in rows]) if rows else np.zeros((0, 6))
        self.grips = self.joints[:, 5]
        self.held = self.pieces[:, 2] - self.rest_z > LIFTED if rows else np.zeros(0, bool)
        self.first_held = int(np.argmax(self.held)) if self.held.any() else len(rows)
        self.k = 0
        self.replans += 1

    def _distance(self, idx, tool, grip):
        return np.linalg.norm(self.tools[idx] - tool, axis=-1) + GRIP_WEIGHT * np.abs(self.grips[idx] - grip)

    def _match(self, tool, grip, held):
        """Index of the plan step whose state is nearest, searching forward from the last match;
        on track, play the plan's next step (the expert's own timing: settle, servo rounds)."""
        n = len(self.cmds)
        nxt = min(self.k + 1, n - 1)
        if self.held[nxt] == held and self._distance(nxt, tool, grip) < ON_TRACK:
            return nxt, True
        idx = np.arange(max(0, self.k - BACK), min(n, self.k + AHEAD))
        idx = idx[self.held[idx] == held]
        if len(idx) == 0:
            idx = np.flatnonzero(self.held == held)
        if len(idx) == 0:
            return None, False
        return int(idx[np.argmin(self._distance(idx, tool, grip))]), False

    def label(self):
        """(6-D joint command, phase name), or None where the expert has no answer from here."""
        env = self.env
        if env.piece_upright(self.slot) <= self.tol.upright_min or not self.ok:
            return None
        p, tool, grip = env.piece_position(self.slot), tool_site(env), env.arm_joint_positions()[5]
        held = p[2] - self.rest_z > LIFTED
        k, on_track = self._match(tool, grip, held)
        placed = not held and np.linalg.norm(p[:2] - np.asarray(self.task.target_xy(env))) < self.tol.placement
        # re-plan when the piece is not where the plan has it - but not once it stands on the
        # target: from there the expert would pick it up and set it down again
        if k is None and held:
            return None             # upstream from a held piece opens the jaws first: it would drop it
        if k is None or (not held and not placed and np.linalg.norm(p - self.pieces[k]) > REPLAN):
            self._plan()            # the piece moved (or the plan never reaches this state)
            if not self.ok:
                return None
            k, on_track = self._match(tool, grip, held)
            if k is None:
                return None
        self.k = k
        cmd = self.cmds[k].copy()
        if not on_track:
            # on track: the expert's own command, servo-bias jumps included. Off track: the
            # expert's lead at that step (command minus its arm state) from the arm's state here,
            # plus a capped pull toward the plan's state - a function of what the policy observes
            q = env.arm_joint_positions()[:5]
            pull = self.joints[k, :5] - q
            m = np.abs(pull).max()
            if m > MAX_STEP:
                pull *= MAX_STEP / m
            cmd[:5] = q + (self.cmds[k, :5] - self.joints[k, :5]) + pull
        last = len(self.cmds) - 1
        self.phase = ("done" if k >= last else "held" if self.held[k] else
                      "reach" if k < self.first_held else "release")
        return cmd, self.phase

    def state(self):
        return (self.k, self.phase, self.ok, self.cmds, self.tools, self.pieces, self.joints,
                self.grips, self.held, self.first_held, self.replans)

    def set_state(self, s):
        (self.k, self.phase, self.ok, self.cmds, self.tools, self.pieces, self.joints,
         self.grips, self.held, self.first_held, self.replans) = s

    def stuck(self):
        """No label from here, without advancing the planner."""
        s = self.state()
        dead = self.label() is None
        self.set_state(s)
        return dead


# -- snapshots --------------------------------------------------------------------------

SPEC = mujoco.mjtState.mjSTATE_INTEGRATION


def snapshot(env):
    s = np.empty(mujoco.mj_stateSize(env.model, SPEC))
    mujoco.mj_getState(env.model, env.data, s, SPEC)
    return s, env._step_count


def restore(env, snap):
    mujoco.mj_setState(env.model, env.data, snap[0], SPEC)
    env._step_count = snap[1]
    mujoco.mj_forward(env.model, env.data)


def tool_site(env):
    return env.ik.tool_pose(env.data, np.zeros(3))[0].copy()


# -- one episode --------------------------------------------------------------------------

def planner_ahead(env, planner, steps):
    """Where the tool would be after `steps` of the planner driving; leaves env untouched."""
    snap, pstate = snapshot(env), planner.state()
    for _ in range(steps):
        out = planner.label()
        if out is None:
            break
        env.apply_action(out[0])
    end = tool_site(env)
    restore(env, snap)
    planner.set_state(pstate)
    return end


def gone_wrong(env, task, before):
    v = env.evaluate(task, before)
    slot = env._slot_for(task)
    toppled = slot is not None and env.piece_upright(slot) <= env.config.tolerances.upright_min
    wrong = v.picked is not None and v.picked != task.source
    return ("disturbed" if v.disturbed else "toppled" if toppled else "wrong piece" if wrong else None), v


def drop_last(recorder, n):
    # ponytail: reaches into the recorder's buffer; an EpisodeRecorder.truncate() if upstream wants it
    buf = recorder._buf
    del buf.states[len(buf.states) - n:], buf.actions[len(buf.actions) - n:]
    for frames in buf.frames.values():
        del frames[len(frames) - n:]


def dagger_episode(env, policy, task, recorder, args):
    before = env.piece_snapshot()
    planner = Planner(env, task)
    policy.reset()
    obs = env.observe()
    recorder.begin(task, record_appearance=True)
    stats = dict(move=task.label, student_steps=0, planner_steps=0, takeovers=[], stop=None)
    steps = 0
    while steps < args.max_steps:
        snap, pstate = snapshot(env), planner.state()
        window = min(args.window, args.max_steps - steps)
        ahead = planner_ahead(env, planner, window)
        recorded = 0
        for _ in range(window):
            out = planner.label()
            if out is None:
                break
            recorder.on_step(out[0])
            recorded += 1
            obs = env.step(policy.select_action(obs, task), images=policy.needs_images())
        why, _ = gone_wrong(env, task, before)
        dev = float(np.linalg.norm(tool_site(env) - ahead))
        if why is None and recorded == window and dev > args.deviation:
            why = f"deviation {dev * 100:.1f}cm"
        if why is None and recorded == window:
            steps += window
            stats["student_steps"] += window
        else:
            # rewind the window, the planner drives from where the policy started it
            restore(env, snap)
            planner.set_state(pstate)
            drop_last(recorder, recorded)
            stats["takeovers"].append(dict(at=steps, why=why or "no label", phase=planner.phase))
            driven = 0
            for _ in range(min(args.takeover, args.max_steps - steps)):
                out = planner.label()
                if out is None:
                    break
                recorder.on_step(out[0])
                env.apply_action(out[0])
                driven += 1
            steps += driven
            stats["planner_steps"] += driven
            wrong = gone_wrong(env, task, before)[0]
            if planner.stuck() or wrong:
                drop_last(recorder, driven)     # these labels led into the failure: not data
                stats["stop"] = dict(planner="could not recover", wrong=wrong, plan_ok=planner.ok,
                                     plan_failed=planner.reason, replans=planner.replans,
                                     k=planner.k, plan_len=len(planner.cmds), phase=planner.phase)
                break
            policy.reset()
            obs = env.observe()
        if planner.phase == "done" and env.evaluate(task, before).success:
            stats["stop"] = "done"
            break
    result = env.evaluate(task, before, steps=steps)
    stats.update(success=bool(result.success), frames=len(recorder._buf.actions), replans=planner.replans,
                 error_mm=round(result.placement_error * 1000, 1))
    if stats["frames"] >= args.min_frames:
        stats["dir"] = recorder.end(result)
    return stats


def make_env(policy_cameras, looks, fixed_camera):
    look = AppearanceConfig.sample(looks, piece_sets=("default",)).model_copy(update=FIXED_CAMERAS[fixed_camera])
    return ChessSimEnv(EnvConfig(appearance=look, control=ControlConfig().model_copy(
        update={"cameras": policy_cameras})))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--dataset-root", required=True, help="the training set, read for the target rate")
    ap.add_argument("--episodes", type=int, default=10)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=2_000_000)
    ap.add_argument("--max-steps", type=int, default=450, help="same budget as evaluate_policy")
    ap.add_argument("--window", type=int, default=15, help="control steps between checks (0.5 s)")
    ap.add_argument("--deviation", type=float, default=0.03, help="m of tool distance that counts as straying")
    ap.add_argument("--takeover", type=int, default=30, help="control steps the planner drives (1 s)")
    ap.add_argument("--min-frames", type=int, default=30)
    ap.add_argument("--chunk", type=int, default=25, help="episodes per scene build (piece size is compiled in)")
    ap.add_argument("--fixed-camera", default="rig")
    ap.add_argument("--planner-only", action="store_true", help="test: the planner drives every step")
    ap.add_argument("--device", default="cuda")
    args = ap.parse_args()

    rng, looks = random.Random(args.seed), np.random.default_rng(args.seed)
    policy = None
    cameras = ControlConfig().cameras
    if not args.planner_only:
        policy = LeRobotPolicy.load(LeRobotPolicyConfig.for_dataset(
            args.checkpoint, args.dataset_root, device=args.device, control_hz=ControlConfig().hz))
        cameras = policy.cameras
    sampler = MoveSampler(randomize_layout=True)
    os.makedirs(args.out, exist_ok=True)
    log = open(os.path.join(args.out, "dagger.jsonl"), "a")
    env = recorder = None
    t0 = time.time()
    for i in range(args.episodes):
        if i % args.chunk == 0:
            if env is not None:
                env.close()
            env = make_env(cameras, looks, args.fixed_camera)
            recorder = EpisodeRecorder(env, RecorderConfig(root=args.out))
        if i:
            env.recolor(AppearanceConfig.sample(looks).model_copy(update=FIXED_CAMERAS[args.fixed_camera]))
        task = sampler.sample(env, rng, i)
        while held_out(task.label):     # the held-out eval moves stay out of training data
            task = sampler.sample(env, rng, i)
        started = time.time()
        if args.planner_only:
            stats = planner_episode(env, task, recorder, args)
        else:
            stats = dagger_episode(env, policy, task, recorder, args)
        stats["seconds"] = round(time.time() - started, 1)
        log.write(json.dumps(stats) + "\n")
        log.flush()
        print(f"[{i + 1}/{args.episodes}] {task.label} {'OK' if stats['success'] else 'FAIL'} "
              f"student {stats.get('student_steps', 0)} planner {stats.get('planner_steps', 0)} "
              f"takeovers {[t['why'] for t in stats.get('takeovers', [])]} stop {stats['stop']} "
              f"frames {stats['frames']} {stats['seconds']}s", flush=True)
    print(f"{args.episodes} episodes in {(time.time() - t0) / 60:.1f} min -> {args.out}")
    env.close()


def planner_episode(env, task, recorder, args):
    """Test mode: the planner drives alone; should match upstream's expert success."""
    before = env.piece_snapshot()
    planner = Planner(env, task)
    recorder.begin(task, record_appearance=True)
    phases, steps, stop = [], 0, None
    while steps < args.max_steps:
        out = planner.label()
        if out is None:
            stop = "no label"
            break
        if not phases or phases[-1] != out[1]:
            phases.append(out[1])
        recorder.on_step(out[0])
        env.apply_action(out[0])
        steps += 1
        if out[1] == "done" and env.evaluate(task, before).success:
            stop = "done"
            break
    result = env.evaluate(task, before, steps=steps)
    stats = dict(move=task.label, success=bool(result.success), stop=stop, steps=steps,
                 phases=phases, frames=len(recorder._buf.actions), replans=planner.replans,
                 error_mm=round(result.placement_error * 1000, 1))
    stats["dir"] = recorder.end(result)
    return stats


if __name__ == "__main__":
    main()
