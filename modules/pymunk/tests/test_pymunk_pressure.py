# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check that a failed pymunk allocation leaves the space usable.

Build the unix port with PYMUNK_FAULT_INJECT=1, then run this file. It fails
each allocation of each operation in turn and compares the space with one that
never failed.
"""

import gc

import pymunk as p


DT = 1 / 60


def body_at(space, x, y):
    body = p.Body(1, 10)
    body.position = (x, y)
    space.add(body)
    return body


def falling_space():
    space = p.Space()
    space.gravity = (0, -100)
    floor = p.Segment(space.static_body, (-50, 0), (50, 0), 1)
    body = body_at(space, 0, 3)
    ball = p.Circle(body, 4)
    ball.collision_type = 1
    body.velocity = (1, -4)
    space.add(floor, ball)
    return space, body, ball


def fingerprint(space):
    return (
        space.current_time_step,
        tuple((tuple(b.position), tuple(b.velocity), b.is_sleeping) for b in space.bodies),
        tuple(space.bodies),
        tuple(space.shapes),
        tuple(space.constraints),
    )


def queries_find_shapes(space):
    static = space.static_body
    return all(space.point_query_nearest(s.body.position, 0) for s in space.shapes if s.body is not static)


def positions(space):
    for _ in range(5):
        space.step(DT)
    return tuple((tuple(b.position), tuple(b.velocity), b.is_sleeping) for b in space.bodies)


def step_contact():
    space, _, _ = falling_space()
    calls = []
    space.on_collision(begin=lambda *_: calls.append("begin"))
    return space, lambda: space.step(DT), calls


def step_pair_and_contact_growth():
    space = p.Space()
    for i in range(18):
        body = body_at(space, 20 * i, 0)
        space.add(p.Poly.create_box(body, (8, 8)))
        body.position = (i / 8, 0)
    return space, lambda: space.step(DT), []


def step_changes_persistence():
    space = p.Space()
    space.collision_persistence = 0
    bodies = []
    for i in range(8):
        body = body_at(space, 20 * i, 0)
        space.add(p.Poly.create_box(body, (8, 8)))
        bodies.append(body)
    space.step(DT)
    for i, body in enumerate(bodies):
        body.position = (i / 8, 0)

    calls = []

    def begin(_, sp, _data):
        sp.collision_persistence = 100
        calls.append("begin")

    space.on_collision(begin=begin)
    return space, lambda: space.step(DT), calls


def step_sleep():
    space, _, _ = falling_space()
    space.sleep_time_threshold = 0.001
    body_at(space, 30, 30)
    return space, lambda: space.step(DT), []


def step_wake():
    space, _, _ = falling_space()
    space.sleep_time_threshold = 1
    sleeping = body_at(space, 10, 3)
    space.add(p.Circle(sleeping, 4))
    space.step(DT)
    sleeping.sleep()
    incoming = body_at(space, 40, 3)
    space.add(p.Circle(incoming, 4))
    incoming.position = (11, 3)
    return space, lambda: space.step(DT), []


def add_body_list_and_token():
    space = p.Space()
    for i in range(16):
        body_at(space, i * 5, 5)
    body = p.Body(1, 10)
    return space, lambda: space.add(body), []


def add_body_array():
    space = p.Space()
    for i in range(19):
        body_at(space, i * 5, 5)
    body = p.Body(1, 10)
    return space, lambda: space.add(body), []


def add_shape_pools():
    space = p.Space()
    body = body_at(space, 0, 2)
    shape = p.Circle(body, 4)
    return space, lambda: space.add(shape), []


def add_shape_resize():
    space = p.Space()
    for i in range(4):
        space.add(p.Circle(body_at(space, i * 10, 2), 2))
    shape = p.Circle(body_at(space, 12, 2), 2)
    return space, lambda: space.add(shape), []


def add_static_under_shapes():
    space = p.Space()
    space.gravity = (0, -100)
    for i in range(12):
        space.add(p.Circle(body_at(space, i * 2, 3), 4))
    floor = p.Segment(space.static_body, (-50, 0), (60, 0), 1)
    return space, lambda: space.add(floor), []


def add_constraint():
    space = p.Space()
    a = body_at(space, 0, 0)
    b = body_at(space, 10, 0)
    for _ in range(4):
        space.add(p.PinJoint(a, b))
    joint = p.PinJoint(a, b)
    return space, lambda: space.add(joint), []


def remove_shape():
    space, _, ball = falling_space()
    space.step(DT)
    calls = []
    # The existing arbiter uses the default handler. Install its callback
    # after the step so remove must reserve its callback wrapper.
    space.on_collision(separate=lambda *_: calls.append("separate"))
    return space, lambda: space.remove(ball), calls


def remove_body():
    space = p.Space()
    body = body_at(space, 5, 5)
    return space, lambda: space.remove(body), []


def remove_constraint():
    space = p.Space()
    joint = p.PinJoint(body_at(space, 0, 0), body_at(space, 10, 0))
    space.add(joint)
    return space, lambda: space.remove(joint), []


def register_pair_and_resize():
    space, _, _ = falling_space()
    for i in range(4):
        space.on_collision(i + 10, i + 20)
    calls = []

    def begin(*_):
        calls.append("pair")
        return False

    return space, lambda: space.on_collision(0, 1, begin=begin), calls


def register_wildcard():
    space, _, _ = falling_space()
    calls = []
    return space, lambda: space.on_collision(1, begin=lambda *_: calls.append("wildcard")), calls


def register_handler_object():
    space, _, _ = falling_space()
    calls = []

    def register():
        handler = space.add_collision_handler(0, 1)
        handler.begin = lambda *_: calls.append("handler")

    return space, register, calls


def reference(fixture):
    space, operation, calls = fixture()
    operation()
    return positions(space), list(calls)


def check_failure(fixture, count, expected):
    gc.collect()
    space, operation, calls = fixture()
    before = fingerprint(space)
    p._fail_after(count)
    try:
        operation()
    except MemoryError:
        assert p._fail_after(-1) == -1, "unexpected heap exhaustion"
        gc.collect()
        assert fingerprint(space) == before, (fixture.__name__, count)
        assert queries_find_shapes(space), (fixture.__name__, count)
        assert not calls, (fixture.__name__, count, calls)
        operation()
        failed = True
    else:
        # -1: a pair could not be added to the tree. The operation finishes and
        # the next step finds the pair again.
        left = p._fail_after(-1)
        assert left in (0, -1), (fixture.__name__, count, left)
        failed = left == -1
    assert (positions(space), calls) == expected, (fixture.__name__, count)
    return failed


if hasattr(p, "_fail_after"):
    scenarios = (
        step_contact, step_pair_and_contact_growth, step_changes_persistence, step_sleep, step_wake,
        add_body_list_and_token, add_body_array, add_shape_pools, add_shape_resize,
        add_static_under_shapes, add_constraint, remove_shape, remove_body, remove_constraint,
        register_pair_and_resize, register_wildcard, register_handler_object,
    )
    total = 0
    for fixture in scenarios:
        expected = reference(fixture)
        for count in range(512):
            if not check_failure(fixture, count, expected):
                break
        else:
            raise AssertionError("allocation sweep did not finish")
        print("%s: %d allocation failures recovered" % (fixture.__name__, count))
        total += count
    print("%d allocation failures recovered across %d scenarios" % (total, len(scenarios)))
else:
    print("skipped: build with PYMUNK_FAULT_INJECT=1")
