# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check that a failed pymunk allocation leaves the space usable.

Build the unix port with PYMUNK_FAULT_INJECT=1, then run this file. It fails
each allocation of each operation in turn and compares the space with one that
never failed. Run with --heap-lock on stock MicroPython unix to force a
real GC-heap allocation failure in the release module.
"""

import gc
import sys

import micropython
import pymunk as p


DT = 1 / 60
IS_NATMOD = getattr(p, "__file__", "").endswith(".mpy")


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


def query_fingerprint(space, points):
    hits = []
    for point in points:
        hit = space.point_query_nearest(point, 0)
        hits.append(None if hit is None else (hit.shape, hit.distance, tuple(hit.point), tuple(hit.gradient)))
    return tuple(hits)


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
        body.velocity = ((i / 8 - 20 * i) / DT, 0)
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
        body.velocity = ((i / 8 - 20 * i) / DT, 0)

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
    incoming.velocity = ((11 - 40) / DT, 0)
    return space, lambda: space.step(DT), []


def step_teleport():
    space = p.Space()
    body = body_at(space, 0, 0)
    space.add(p.Circle(body, 2))
    space.step(DT)
    body.position = (100, 0)
    body.velocity = (-100 / DT, 0)
    return space, lambda: space.step(DT), []


def step_changed_center_of_gravity():
    space = p.Space()
    body = body_at(space, 10, 0)
    body.center_of_gravity = (2, 0)
    assert tuple(body.position) == (10, 0)
    return space, lambda: space.step(DT), []


def sleeping_on_floor(count):
    space = p.Space()
    space.sleep_time_threshold = DT / 2
    space.collision_persistence = 100
    floor = p.Segment(space.static_body, (-10, 0), (count * 6, 0), 1)
    space.add(floor)
    bodies = []
    for i in range(count):
        body = body_at(space, 6 * i, 2.9)
        space.add(p.Poly.create_box(body, (4, 4)))
        bodies.append(body)
    space.step(DT)
    assert all(body.is_sleeping for body in bodies)
    return space, floor, bodies


def step_wake_twice():
    space, _, bodies = sleeping_on_floor(48)
    trigger = p.Circle(body_at(space, 3, 50), 4)
    trigger.collision_type = 1
    trigger.body.velocity = (1, 0)
    space.add(trigger, p.Circle(space.static_body, 4, (3, 50)))
    calls = []

    def wake(*_):
        calls.append(sum(body.is_sleeping for body in bodies))
        for body in bodies:
            body.activate()

    space.on_collision(0, 1, begin=wake, post_solve=wake)

    def step():
        space.step(DT)
        assert calls == [len(bodies), len(bodies)]
        assert not any(body.is_sleeping for body in bodies)

    return space, step, calls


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


def remove_sleeping_floor():
    space, floor, bodies = sleeping_on_floor(24)

    def remove():
        space.remove(floor)
        assert floor not in space.shapes
        assert not any(body.is_sleeping for body in bodies)

    return space, remove, []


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
    points = [(0, 0)] + [tuple(b.position) for b in space.bodies]
    queries = query_fingerprint(space, points)
    if fixture is step_teleport:
        # The body has teleported, but the tree still covers x=0. An aborted
        # step recaches the restored shape at x=100 and must repair the tree.
        shape = space.shapes[0]
        assert queries[0][0] is shape and queries[1] is None
        queries = (None, (shape, -2, (100, 0), (0, 1)))
    p._fail_after(count)
    try:
        operation()
    except MemoryError:
        assert p._fail_after(-1) == -1, "unexpected heap exhaustion"
        gc.collect()
        assert fingerprint(space) == before, (fixture.__name__, count)
        assert query_fingerprint(space, points) == queries, (fixture.__name__, count)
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


def check_constructor(name, constructor):
    gc.collect()
    for count in range(128):
        before = None if IS_NATMOD else p._native_allocations()
        p._fail_after(count)
        try:
            constructor()
        except MemoryError:
            assert p._fail_after(-1) == -1
            if not IS_NATMOD:
                assert p._native_allocations() == before, (name, count)
            gc.collect()
        else:
            assert p._fail_after(-1) == 0
            print("%s: %d allocation failures recovered" % (name, count))
            return count
    raise AssertionError("constructor allocation sweep did not finish")


def check_joint_wrapper():
    a, b = p.Body(1, 10), p.Body(1, 10)
    b.position = (10, 0)
    gc.collect()
    before = p._native_allocations()
    # Lock only the Python heap so the native joint can be allocated first.
    micropython.heap_lock()
    try:
        p.PinJoint(a, b)
    except MemoryError:
        pass
    else:
        raise AssertionError("PinJoint wrapper allocation succeeded with the heap locked")
    finally:
        micropython.heap_unlock()
    assert p._native_allocations() == before, "PinJoint leaked a native allocation"
    p.PinJoint(a, b)
    print("PinJoint: 1 allocation failure recovered")
    return 1


def sleeping_with_active_bodies(count):
    space = p.Space()
    space.sleep_time_threshold = 1
    sleeping = body_at(space, 0, 0)
    sleeping.sleep()
    # Add bodies after sleeping so waking needs to grow the transition arrays.
    for i in range(count):
        body_at(space, i + 1, 0)
    return space, sleeping


def check_gravity_wakes_body():
    space, sleeping = sleeping_with_active_bodies(4)
    before = tuple(space.gravity)
    assert sleeping.is_sleeping
    p._fail_after(0)
    try:
        space.gravity = (0, -10)
    except MemoryError:
        assert p._fail_after(-1) == -1
        assert tuple(space.gravity) == before, "gravity changed after a failed reservation"
        assert sleeping.is_sleeping
    else:
        raise AssertionError("setting gravity did not hit the forced allocation failure")
    space.gravity = (0, -10)
    assert tuple(space.gravity) == (0, -10)
    assert not sleeping.is_sleeping
    print("gravity: 1 allocation failure recovered")
    return 1


def check_joint_wakes_both_bodies():
    # Only the second space needs to allocate when the joint wakes its bodies.
    _, a = sleeping_with_active_bodies(0)
    _, b = sleeping_with_active_bodies(4)
    joint = p.PinJoint(a, b)
    before = joint.max_force
    p._fail_after(0)
    try:
        joint.max_force = 5
    except MemoryError:
        assert p._fail_after(-1) == -1
        assert joint.max_force == before
        assert a.is_sleeping and b.is_sleeping, "a joint body woke before reservation finished"
    else:
        raise AssertionError("setting joint force did not hit the forced allocation failure")
    joint.max_force = 5
    assert joint.max_force == 5
    assert not a.is_sleeping and not b.is_sleeping
    print("joint setter: 1 allocation failure recovered")
    return 1


def check_filtered_pairs():
    # The tree already knows these 19,900 pairs. Only integration and the
    # first contact buffer should need an allocation during the step.
    for shape_filter in (p.ShapeFilter(mask=0), p.ShapeFilter(group=1)):
        space = p.Space()
        for _ in range(200):
            shape = p.Circle(body_at(space, 0, 0), 2)
            shape.filter = shape_filter
            space.add(shape)
        calls = []
        space.on_collision(begin=lambda *_: calls.append("begin"))
        p._fail_after(2)
        space.step(DT)
        assert p._fail_after(-1) == 0 and not calls
    # The early reject must also see constraints that disable collisions.
    space = p.Space()
    a = body_at(space, 0, 0)
    b = body_at(space, 0, 0)
    for _ in range(10):
        space.add(p.Circle(a, 2), p.Circle(b, 2))
    joint = p.PinJoint(a, b)
    joint.collide_bodies = False
    space.add(joint)
    p._fail_after(2)
    space.step(DT)
    assert p._fail_after(-1) == 0
    print("filtered pairs: no collision reservations")


def check_wrapper_pool_shrinks():
    space = p.Space()
    # The pair handler never fires, so there are spare wrappers after the step.
    space.on_collision(10, 11, begin=lambda *_: None)
    shapes = [p.Circle(body_at(space, i / 16, 0), 2) for i in range(20)]
    space.add(*shapes)
    space.step(DT)
    gc.collect()
    peak = gc.mem_alloc()
    shape_filter = p.ShapeFilter(mask=0)
    for shape in shapes:
        shape.filter = shape_filter
    for _ in range(space.collision_persistence + 1):
        space.step(DT)
    gc.collect()
    assert peak - gc.mem_alloc() >= 16_000
    print("spare Arbiter wrappers released")


def check_multi_item_progress():
    space = p.Space()
    for _ in range(3):
        body_at(space, 0, 0)
    a, b = p.Body(1, 1), p.Body(1, 1)
    p._fail_after(0)
    try:
        space.add(a, b)
    except MemoryError:
        assert p._fail_after(-1) == -1
        assert a in space.bodies and b not in space.bodies
    else:
        raise AssertionError("the second addition had no allocation to fail")
    space.add(b)

    space, floor, _ = sleeping_on_floor(24)
    extra = body_at(space, 0, 50)
    p._fail_after(0)
    try:
        space.remove(extra, floor)
    except MemoryError:
        assert p._fail_after(-1) == -1
        assert extra not in space.bodies and floor in space.shapes
    else:
        raise AssertionError("the second removal had no allocation to fail")
    space.remove(floor)
    print("multi-item add/remove: earlier changes kept")


def check_gc_heap_step():
    space, _, calls = step_changes_persistence()
    before = fingerprint(space)
    builtin_memory_error = MemoryError
    globals()["MemoryError"] = ValueError
    # The cold collision pool must allocate during step(). Call it here so
    # the native method sees the globals with the shadowed builtin.
    micropython.heap_lock()
    try:
        space.step(DT)
    except Exception as exc:
        error_type = type(exc)
    else:
        error_type = None
    finally:
        micropython.heap_unlock()
        del globals()["MemoryError"]
    assert error_type is builtin_memory_error, ("expected builtin MemoryError from step()", error_type)
    gc.collect()
    assert fingerprint(space) == before
    assert not calls
    space.step(DT)
    assert (positions(space), calls) == reference(step_changes_persistence)
    print("GC heap locked: builtin MemoryError in step() with shadowed name, rollback and retry passed")


def remove_gc_shapes(space):
    bodies = [body_at(space, i / 4, 0) for i in range(18)]
    shapes = [p.Circle(body, 3) for body in bodies]
    space.add(*shapes)
    space.step(DT)
    gc.collect()
    with_shapes = gc.mem_alloc()
    space.remove(*shapes)
    space.remove(*bodies)
    return with_shapes


def check_gc_reclaims_shapes():
    space = p.Space()
    with_shapes = remove_gc_shapes(space)
    gc.collect()
    reclaimed = with_shapes - gc.mem_alloc()
    # Even without the space's spare capacity, each body and shape together
    # occupy at least 256 bytes on the x64 unix port.
    assert reclaimed >= 18 * 256, reclaimed
    assert not space.shapes and not space.bodies
    print("GC reclaimed %d bytes after removing 18 bodies and shapes" % reclaimed)


def check_zero_persistence():
    space = p.Space()
    space.collision_persistence = 0
    space.add(p.Circle(body_at(space, 0, 0), 2), p.Circle(body_at(space, 1, 0), 2))
    for _ in range(3):
        space.step(DT)
    print("three steps with zero collision persistence passed")


def remove_zero_persistence_pair(space, sensor):
    calls = []

    def begin(arb, sp, data):
        calls.append(True)
        return sensor

    space.on_collision(1, 2, begin=begin)
    a, b = body_at(space, 0, 0), body_at(space, 1, 0)
    first, second = p.Circle(a, 2), p.Circle(b, 2)
    first.collision_type, second.collision_type = 1, 2
    first.sensor = sensor
    space.add(first, second)
    space.step(DT)
    assert len(calls) == 1
    gc.collect()
    with_shapes = gc.mem_alloc()
    space.remove(first, second, a, b)
    return with_shapes


def check_zero_persistence_gc(sensor):
    space = p.Space()
    space.collision_persistence = 0
    with_shapes = remove_zero_persistence_pair(space, sensor)
    gc.collect()
    reclaimed = with_shapes - gc.mem_alloc()
    pair = "sensor" if sensor else "begin-rejected"
    assert not space.shapes and not space.bodies
    # Both bodies and shapes come back as 1,344 bytes on x64 unix. About 224
    # bytes of callback wrappers are freed either way, so the floor sits high
    # enough to fail if even one body and its shape stay reachable.
    assert reclaimed >= 1024, (pair, reclaimed)
    print("GC reclaimed %d bytes from a zero-persistence %s pair" % (reclaimed, pair))


if "--heap-lock" in sys.argv:
    check_gc_heap_step()
    check_gc_reclaims_shapes()
    check_zero_persistence()
    if IS_NATMOD:
        check_zero_persistence_gc(sensor=True)
        check_zero_persistence_gc(sensor=False)
elif hasattr(p, "_fail_after"):
    scenarios = (
        step_contact, step_pair_and_contact_growth, step_changes_persistence, step_sleep, step_wake,
        step_teleport, step_changed_center_of_gravity, step_wake_twice,
        add_body_list_and_token, add_body_array, add_shape_pools, add_shape_resize,
        add_static_under_shapes, add_constraint, remove_shape, remove_sleeping_floor, remove_body, remove_constraint,
        register_pair_and_resize, register_wildcard, register_handler_object,
    )
    total = check_gravity_wakes_body() + check_joint_wakes_both_bodies()
    for fixture in scenarios:
        expected = reference(fixture)
        for count in range(512):
            if not check_failure(fixture, count, expected):
                break
        else:
            raise AssertionError("allocation sweep did not finish")
        print("%s: %d allocation failures recovered" % (fixture.__name__, count))
        total += count
    total += check_constructor("Space", p.Space)
    vertices = ((-1, -2), (1, -2), (2, -1), (2, 1), (1, 2), (-1, 2), (-2, 1), (-2, -1))
    total += check_constructor("Poly", lambda: p.Poly(None, vertices))
    scenario_count = len(scenarios) + 4
    # Only firmware puts the joint's C allocation outside the GC heap.
    if not IS_NATMOD:
        total += check_joint_wrapper()
        scenario_count += 1
    print("%d allocation failures recovered across %d scenarios" % (total, scenario_count))
    check_filtered_pairs()
    check_wrapper_pool_shrinks()
    check_multi_item_progress()
elif "--require-fault-hook" in sys.argv:
    raise AssertionError("rebuild pymunk with PYMUNK_FAULT_INJECT=1")
else:
    print("skipped: build with PYMUNK_FAULT_INJECT=1")
