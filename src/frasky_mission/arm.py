"""Watch and repair the simulated arm (simulator container only).

Near a singular posture the organizers' Cartesian impedance controller can compute "not a number" torques. They are fed
back as the last commanded torque, so every later command is NaN too: the arm is dead and restarting or reloading the
controller does not help. Writing finite torques with another controller clears it. The arm still sits in the singular
posture then, where the original controller fails again at once, so it is first moved to its home posture.
"""
import math
import time

import rospy
from controller_manager_msgs.srv import LoadController, SwitchController, UnloadController
from franka_msgs.msg import FrankaState
from std_msgs.msg import Float64MultiArray

NS = "/frasky_panda/"
MAIN, RESET = "cartesian_impedance_controller", "torque_reset"


HOME_Q = (0.0, -0.785, 0.0, -2.356, 0.0, 1.571, 0.785)  # start posture of the simulated arm
KP = (120.0, 120.0, 100.0, 100.0, 30.0, 20.0, 8.0)
KD = (20.0, 20.0, 15.0, 15.0, 3.0, 2.0, 0.6)
MAX_TAU = (60.0, 60.0, 60.0, 60.0, 10.0, 10.0, 8.0)
SPEED = 0.6  # rad/s


class ArmWatch:
    def __init__(self):
        self.dead = False
        self.q = self.dq = None
        rospy.Subscriber(NS + "franka_state_controller/franka_states", FrankaState, self._cb, queue_size=1)

    def _cb(self, m):
        self.dead = any(math.isnan(v) for v in m.tau_J_d)
        self.q, self.dq = m.q, m.dq

    def go_home(self, pub):
        """Joint-space move to HOME_Q with the torque controller (the simulator compensates gravity). True if reached."""
        start, t0 = list(self.q), rospy.get_time()
        span = max(1.0, max(abs(h - q) for h, q in zip(HOME_Q, start)) / SPEED)
        while not rospy.is_shutdown() and rospy.get_time() - t0 < span + 3.0:
            u = min(1.0, (rospy.get_time() - t0) / span)
            u = u * u * (3 - 2 * u)
            tau = [max(-m, min(m, kp * (s + u * (h - s) - q) - kd * dq)) for s, h, q, dq, kp, kd, m in
                   zip(start, HOME_Q, self.q, self.dq, KP, KD, MAX_TAU)]
            pub.publish(Float64MultiArray(data=tau))
            if u >= 1.0 and max(abs(h - q) for h, q in zip(HOME_Q, self.q)) < 0.1:
                return True
            time.sleep(0.004)
        return False

    def repair(self):
        """True if the arm takes finite commands again."""
        cm = NS + "controller_manager/"
        call = lambda name, kind, *a: rospy.ServiceProxy(cm + name, kind)(*a).ok
        rospy.wait_for_service(cm + "switch_controller", timeout=10)
        rospy.set_param(NS + RESET, {"type": "effort_controllers/JointGroupEffortController",
                                     "joints": ["frasky_panda_joint%d" % i for i in range(1, 8)]})
        call("load_controller", LoadController, RESET)
        call("switch_controller", SwitchController, [RESET], [MAIN], 2, False, 5.0)
        pub = rospy.Publisher(NS + RESET + "/command", Float64MultiArray, queue_size=1)
        time.sleep(0.3)
        self.reached = self.go_home(pub)
        ok = call("switch_controller", SwitchController, [MAIN], [RESET], 2, False, 5.0)
        call("unload_controller", UnloadController, RESET)
        time.sleep(1.0)
        return ok and not self.dead
