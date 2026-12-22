# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""pymunk's contract. Runs on MicroPython and CircuitPython (unix and boards)
and on CPython against desktop pymunk, which has the same API.

    micropython test_pymunk.py
    python3 test_pymunk.py

Bars fixed before the first run:

- Vec2d does the arithmetic and indexing a script uses, from tuples too;
- a body in free fall lands where Chipmunk's integrator says, and an elastic
  ball bounces back to about where it fell from;
- three boxes stack and come to rest in order;
- each joint holds what it promises: a pin its distance, a slide its range, a
  spring its rest length, a pivot its point, a motor its rate;
- begin and separate callbacks fire once each for one contact, carry their
  data, can reject the contact, can't change the space while it steps, and an
  exception in one comes out of step() with the space usable again;
- ShapeFilter groups, categories and masks decide who collides;
- point and segment queries find the nearest shape and the first hit;
- changing gravity wakes bodies in every sleeping component;
- 50 spaces, with bodies, shapes, joints and callbacks, dropped in any order
  leave nothing behind and crash nothing, including objects that outlive
  their space;
- bad arguments raise, and an object can't be added twice;
- a 50-body step takes tens of microseconds on a desktop and a few
  milliseconds on a microcontroller (printed, not asserted).
"""

import gc
import sys
import time

import pymunk
from pymunk import Body, Circle, DampedSpring, PinJoint, PivotJoint, Poly, Segment, ShapeFilter, SimpleMotor, SlideJoint
from pymunk import Space, Vec2d

try:
    ticks_us = time.ticks_us
    ticks_diff = time.ticks_diff
except AttributeError:
    def ticks_us():
        return int(time.perf_counter() * 1000000)

    def ticks_diff(a, b):
        return a - b

failures = []


def check(name, cond, detail=""):
    if not cond:
        failures.append(name)
        print("FAIL", name, detail)


def near(a, b, tol):
    return abs(a - b) <= tol


def raises(exc, fn, *args):
    try:
        fn(*args)
    except exc:
        return True
    except Exception as e:
        print("  raised", type(e), "not", exc)
        return False
    return False


def ground(space, y=0, radius=2):
    floor = Segment(space.static_body, (-1000, y), (1000, y), radius)
    floor.friction = 1.0
    space.add(floor)
    return floor


def run(space, steps, dt=1 / 60):
    for _ in range(steps):
        space.step(dt)


# --- Vec2d ----------------------------------------------------------------------


def test_vec2d():
    v = Vec2d(3, 4)
    check("vec x y", v.x == 3 and v.y == 4)
    check("vec index", v[0] == 3 and v[1] == 4 and v[-1] == 4)
    check("vec len", len(v) == 2)
    check("vec unpack", tuple(v) == (3, 4))
    x, y = v
    check("vec unpack 2", (x, y) == (3, 4))
    check("vec default", Vec2d() == Vec2d(0, 0) and Vec2d(2).y == 0)
    check("vec length", near(v.length, 5, 1e-5))
    check("vec abs", near(abs(v), 5, 1e-5))
    check("vec add", v + Vec2d(1, 1) == Vec2d(4, 5) and v + (1, 1) == Vec2d(4, 5))
    check("vec sub", v - (1, 1) == Vec2d(2, 3))
    check("vec mul", v * 2 == Vec2d(6, 8))
    check("vec div", v / 2 == Vec2d(1.5, 2))
    check("vec neg", -v == Vec2d(-3, -4))
    check("vec dot", near(v.dot((1, 0)), 3, 1e-6) and near(v.dot(Vec2d(0, 1)), 4, 1e-6))
    check("vec cross", near(Vec2d(1, 0).cross(Vec2d(0, 1)), 1, 1e-6))
    n = v.normalized()
    check("vec normalized", near(n.length, 1, 1e-5) and near(n.x, 0.6, 1e-5))
    r = Vec2d(1, 0).rotated(1.5707964)
    check("vec rotated", near(r.x, 0, 1e-5) and near(r.y, 1, 1e-5))
    check("vec angle", near(Vec2d(0, 1).angle, 1.5707964, 1e-5))
    check("vec distance", near(Vec2d(0, 0).get_distance((3, 4)), 5, 1e-5))
    check("vec zero div", raises(ZeroDivisionError, lambda: v / 0))
    if getattr(pymunk, "__file__", "").endswith(".mpy"):
        exception_type = ZeroDivisionError
        globals()["ZeroDivisionError"] = ValueError
        try:
            check("vec zero div with shadowed builtin", raises(exception_type, lambda: v / 0))
        finally:
            del globals()["ZeroDivisionError"]
    check("vec immutable", raises((AttributeError, TypeError), setattr, v, "x", 1))
    check("vec ne", Vec2d(1, 2) != Vec2d(1, 3) and not (Vec2d(1, 2) != Vec2d(1, 2)))
    check("vec bad index", raises(IndexError, lambda: v[2]))
    check("vec bad arg", raises((TypeError, ValueError), lambda: Vec2d(1, 2) + 5))


def test_shadowed_float():
    if not getattr(pymunk, "__file__", "").endswith(".mpy"):
        return
    globals()["float"] = int
    try:
        scaled = tuple(Vec2d(1.5, 2) * 2.5)
    except Exception as exc:
        check("vec scale with shadowed float", False, repr(exc))
    else:
        check("vec scale with shadowed float", scaled == (3.75, 5.0), scaled)
    finally:
        del globals()["float"]


def test_shadowed_type_error():
    if not getattr(pymunk, "__file__", "").endswith(".mpy"):
        return
    builtin_type_error = TypeError
    globals()["TypeError"] = ValueError
    try:
        pymunk.Vec2d(object())
    except Exception as exc:
        check("vec bad arg with shadowed TypeError", type(exc) is builtin_type_error, type(exc))
    else:
        check("vec bad arg with shadowed TypeError", False, "no exception")
    finally:
        del globals()["TypeError"]


# --- Bodies and integration ------------------------------------------------------


def test_freefall():
    space = Space()
    space.gravity = (0, -100)
    check("gravity", space.gravity == Vec2d(0, -100))
    body = Body(1, 1)
    space.add(body)
    dt = 0.01
    run(space, 100, dt)
    # Chipmunk moves the body with the old velocity, then applies gravity: y = g dt^2 n (n - 1) / 2
    check("freefall y", near(body.position.y, -100 * dt * dt * 100 * 99 / 2, 0.05), body.position)
    check("freefall v", near(body.velocity.y, -100, 0.01), body.velocity)
    check("freefall x", near(body.position.x, 0, 1e-6))
    check("body in space", body in space.bodies and len(space.bodies) == 1)


def test_body_properties():
    b = Body(2, 5)
    check("mass moment", near(b.mass, 2, 1e-6) and near(b.moment, 5, 1e-6))
    b.position = (3, 4)
    b.velocity = Vec2d(1, 2)
    b.angle = 0.5
    b.angular_velocity = 0.25
    b.force = (7, 8)
    b.torque = 9
    check("position", b.position == Vec2d(3, 4))
    check("velocity", b.velocity == Vec2d(1, 2))
    check("angle", near(b.angle, 0.5, 1e-6) and near(b.angular_velocity, 0.25, 1e-6))
    check("force torque", b.force == Vec2d(7, 8) and near(b.torque, 9, 1e-6))
    w = b.local_to_world((1, 0))
    check("local_to_world", near(w.x, 3 + 0.87758, 1e-3) and near(w.y, 4 + 0.47943, 1e-3), w)
    back = b.world_to_local(w)
    check("world_to_local", near(back.x, 1, 1e-4) and near(back.y, 0, 1e-4), back)
    check("types", (Body.DYNAMIC, Body.KINEMATIC, Body.STATIC) == (0, 1, 2) and b.body_type == Body.DYNAMIC)
    k = Body(body_type=Body.KINEMATIC)
    s = Body(body_type=Body.STATIC)
    check("kinematic static", k.body_type == Body.KINEMATIC and s.body_type == Body.STATIC)
    check("not sleeping", b.is_sleeping is False)
    b.apply_impulse_at_local_point((2, 0))
    check("impulse", near(b.velocity.x, 1 + 0.87758, 1e-3) and near(b.velocity.y, 2 + 0.47943, 1e-3), b.velocity)
    b2 = Body(1, 1)
    b2.apply_impulse_at_world_point((0, 3), (0, 0))
    check("impulse world", near(b2.velocity.y, 3, 1e-5))
    b2.apply_force_at_local_point((4, 0))
    check("force local", b2.force == Vec2d(4, 0))
    check("bad body type", raises(ValueError, Body, 1, 1, 9))


def test_elastic_bounce():
    space = Space()
    space.gravity = (0, -900)
    floor = ground(space)
    floor.elasticity = 1.0
    body = Body(1, 100)
    body.position = (0, 100)
    ball = Circle(body, 10)
    ball.elasticity = 1.0
    space.add(body, ball)
    hit = False
    peak = 0
    for _ in range(240):
        space.step(1 / 120)
        y = body.position.y
        if body.velocity.y > 0:
            hit = True
        if hit and y > peak:
            peak = y
    check("bounce happened", hit)
    check("bounce height", 85 < peak < 115, peak)
    # an inelastic ball stays down
    space2 = Space()
    space2.gravity = (0, -900)
    ground(space2).elasticity = 0.0
    b2 = Body(1, 100)
    b2.position = (0, 100)
    c2 = Circle(b2, 10)
    c2.elasticity = 0.0
    space2.add(b2, c2)
    run(space2, 240, 1 / 120)
    check("rests on floor", near(b2.position.y, 12, 1.0) and abs(b2.velocity.y) < 5, (b2.position, b2.velocity))


def test_box_stack():
    space = Space()
    space.gravity = (0, -900)
    ground(space)
    bodies = []
    for i in range(3):
        body = Body(1, pymunk.moment_for_box(1, (20, 20)))
        body.position = (0, 12 + i * 21)
        box = Poly.create_box(body, (20, 20))
        box.friction = 0.8
        space.add(body, box)
        bodies.append(body)
    run(space, 400)
    ys = [b.position.y for b in bodies]
    check("stack order", ys[0] < ys[1] < ys[2], ys)
    check("stack heights", near(ys[0], 12, 1.5) and near(ys[1] - ys[0], 20, 1.5) and near(ys[2] - ys[1], 20, 1.5), ys)
    check("stack at rest", all(abs(b.velocity.y) < 2 and abs(b.position.x) < 2 for b in bodies), [b.velocity for b in bodies])


def test_shapes():
    body = Body(1, 1)
    c = Circle(body, 5, (1, 2))
    check("circle", near(c.radius, 5, 1e-6) and c.offset == Vec2d(1, 2) and c.body is body)
    check("circle area", near(c.area, 78.5398, 0.01), c.area)
    c.elasticity = 0.5
    c.friction = 0.25
    c.collision_type = 7
    c.sensor = True
    check("shape props", near(c.elasticity, 0.5, 1e-6) and near(c.friction, 0.25, 1e-6) and c.collision_type == 7 and c.sensor is True)
    c.sensor = False
    seg = Segment(body, (0, 0), (10, 0), 1)
    check("segment", seg.a == Vec2d(0, 0) and seg.b == Vec2d(10, 0) and near(seg.radius, 1, 1e-6))
    poly = Poly(body, [(0, 0), (10, 0), (10, 10), (0, 10)])
    check("poly area", near(poly.area, 100, 0.01), poly.area)
    check("poly vertices", len(poly.get_vertices()) == 4)
    poly2 = Poly(body, [(0, 0), (10, 0), (0, 10)], radius=1)
    check("poly radius", near(poly2.radius, 1, 1e-6))
    box = Poly.create_box(body, (4, 6))
    l, b, r, t = box.bb
    check("box bb", near(r - l, 4, 1e-4) and near(t - b, 6, 1e-4), box.bb)
    check("box area", near(box.area, 24, 0.01))
    check("filter default", c.filter == ShapeFilter())
    check("moment_for_circle", near(pymunk.moment_for_circle(2, 0, 3), 9, 1e-4), pymunk.moment_for_circle(2, 0, 3))
    check("moment_for_box", near(pymunk.moment_for_box(12, (2, 3)), 13, 1e-3), pymunk.moment_for_box(12, (2, 3)))
    check("moment_for_segment", pymunk.moment_for_segment(1, (0, 0), (10, 0), 1) > 8)
    check("moment_for_poly", near(pymunk.moment_for_poly(12, [(-1, -1.5), (1, -1.5), (1, 1.5), (-1, 1.5)]), 13, 1e-2))
    check("shape no body", Circle(None, 3).body is None)
    check("shape bad body", raises(TypeError, Circle, 5, 3))


# --- Joints ---------------------------------------------------------------------


def hanging(space, x=50, y=0, mass=1):
    body = Body(mass, 1000)
    body.position = (x, y)
    space.add(body, Circle(body, 3))
    return body


def test_joints():
    space = Space()
    space.gravity = (0, -300)
    s = space.static_body
    # pin
    b = hanging(space)
    pin = PinJoint(s, b, (0, 0), (0, 0))
    space.add(pin)
    run(space, 240)
    check("pin distance", near(b.position.length, 50, 1.5), b.position)
    check("pin props", near(pin.distance, 50, 1e-3) and pin.a is s and pin.b is b)
    # slide
    space2 = Space()
    space2.gravity = (0, -300)
    b2 = hanging(space2, 15, 0)
    slide = SlideJoint(space2.static_body, b2, (0, 0), (0, 0), 10, 20)
    space2.add(slide)
    run(space2, 240)
    check("slide max", near(b2.position.length, 20, 0.6) and b2.position.length <= 20.6, b2.position)
    check("slide props", near(slide.min, 10, 1e-6) and near(slide.max, 20, 1e-6))
    # spring: equilibrium extension m g / k
    space3 = Space()
    space3.gravity = (0, -100)
    space3.damping = 0.5
    b3 = hanging(space3, 0, -50)
    spring = DampedSpring(space3.static_body, b3, (0, 0), (0, 0), 50, 200, 5)
    space3.add(spring)
    run(space3, 900)
    check("spring rest", near(b3.position.y, -50.5, 0.3), b3.position)
    check("spring props", near(spring.rest_length, 50, 1e-6) and near(spring.stiffness, 200, 1e-4) and near(spring.damping, 5, 1e-6))
    # pivot
    space4 = Space()
    space4.gravity = (0, -300)
    b4 = hanging(space4, 30, 0)
    pivot = PivotJoint(space4.static_body, b4, (0, 0), (-30, 0))
    space4.add(pivot)
    run(space4, 240)
    anchor = b4.local_to_world((-30, 0))
    check("pivot holds", anchor.length < 0.6, anchor)
    pivot_world = PivotJoint(space4.static_body, b4, (0, 0))
    check("pivot world", pivot_world.anchor_a is not None)
    # motor
    space5 = Space()
    wheel = Body(1, 50)
    space5.add(wheel, Circle(wheel, 5))
    motor = SimpleMotor(space5.static_body, wheel, 2.0)
    space5.add(motor)
    run(space5, 120)
    # the motor drives the relative rate b - a to -rate, as in desktop pymunk
    check("motor rate", near(wheel.angular_velocity, -2.0, 0.05), wheel.angular_velocity)
    motor.rate = 0
    run(space5, 60)
    check("motor stop", abs(wheel.angular_velocity) < 0.05, wheel.angular_velocity)
    # constraints list and removal
    check("constraints listed", pin in space.constraints and len(space.constraints) == 1)
    space.remove(pin)
    check("constraint removed", len(space.constraints) == 0 and pin.space is None)
    check("joint bad body", raises(TypeError, PinJoint, 1, 2))


# --- Collisions -----------------------------------------------------------------


def ball_over_floor(space, ctype_ball=1, ctype_floor=2):
    floor = ground(space)
    floor.collision_type = ctype_floor
    body = Body(1, 100)
    body.position = (0, 40)
    ball = Circle(body, 10)
    ball.collision_type = ctype_ball
    ball.elasticity = 0.0
    space.add(body, ball)
    return body, ball, floor


def test_callbacks():
    space = Space()
    space.gravity = (0, -900)
    body, ball, floor = ball_over_floor(space)
    events = []

    def begin(arb, sp, data):
        events.append(("begin", arb.shapes[0] is ball, arb.shapes[1] is floor, sp is space, data))

    def separate(arb, sp, data):
        events.append(("separate", arb.is_removal if hasattr(arb, "is_removal") else None))

    space.on_collision(1, 2, begin=begin, separate=separate, data="tag")
    run(space, 120)
    begins = [e for e in events if e[0] == "begin"]
    check("one begin", len(begins) == 1, events)
    check("begin args", begins and begins[0][1:] == (True, True, True, "tag"), begins)
    check("no separate yet", not [e for e in events if e[0] == "separate"], events)
    space.remove(ball, body)
    check("separate on removal", len([e for e in events if e[0] == "separate"]) == 1, events)

    # pre_solve and post_solve see the contact
    space2 = Space()
    space2.gravity = (0, -900)
    body2, ball2, floor2 = ball_over_floor(space2)
    seen = {"pre": 0, "post": 0, "impulse": 0.0, "normal": None}

    def pre(arb, sp, data):
        seen["pre"] += 1

    def post(arb, sp, data):
        seen["post"] += 1
        seen["impulse"] += arb.total_impulse.length
        seen["normal"] = arb.normal

    space2.on_collision(1, 2, pre_solve=pre, post_solve=post)
    run(space2, 120)
    check("pre and post", seen["pre"] > 10 and seen["post"] > 10, seen)
    check("contact impulse", seen["impulse"] > 100, seen)
    check("contact normal", seen["normal"] is not None and abs(seen["normal"].y) > 0.99, seen["normal"])

    # rejecting a contact lets the ball through
    space3 = Space()
    space3.gravity = (0, -900)
    body3, ball3, floor3 = ball_over_floor(space3)

    def reject(arb, sp, data):
        arb.process_collision = False

    space3.on_collision(1, 2, begin=reject, pre_solve=reject)
    run(space3, 120)
    check("rejected falls through", body3.position.y < -20, body3.position)

    # the old return-False way works too
    space4 = Space()
    space4.gravity = (0, -900)
    body4, ball4, floor4 = ball_over_floor(space4)
    space4.on_collision(1, 2, begin=lambda a, s, d: False)
    run(space4, 120)
    check("returning False rejects", body4.position.y < -20, body4.position)

    # the other spelling
    space5 = Space()
    space5.gravity = (0, -900)
    body5, ball5, floor5 = ball_over_floor(space5)
    count = []
    handler = space5.add_collision_handler(1, 2)
    handler.begin = lambda a, s, d: count.append(1)
    run(space5, 120)
    check("add_collision_handler", count == [1], count)

    # a wildcard
    space6 = Space()
    space6.gravity = (0, -900)
    body6, ball6, floor6 = ball_over_floor(space6)
    wild = []
    space6.on_collision(1, None, begin=lambda a, s, d: wild.append(1))
    run(space6, 120)
    check("wildcard", wild == [1], wild)


def test_callback_rules():
    space = Space()
    space.gravity = (0, -900)
    body, ball, floor = ball_over_floor(space)
    outcome = []

    def meddle(arb, sp, data):
        try:
            sp.add(Body(1, 1))
        except RuntimeError:
            outcome.append("locked")
        try:
            sp.step(0.01)
        except RuntimeError:
            outcome.append("no step")

    space.on_collision(1, 2, begin=meddle)
    run(space, 120)
    check("space locked in callback", outcome == ["locked", "no step"], outcome)

    # an exception leaves step() as itself, once, and the space still works
    space2 = Space()
    space2.gravity = (0, -900)
    body2, ball2, floor2 = ball_over_floor(space2)

    def boom(arb, sp, data):
        raise KeyError("callback")

    space2.on_collision(1, 2, begin=boom)
    got = None
    try:
        run(space2, 120)
    except KeyError as e:
        got = e
    check("exception leaves step", got is not None)
    space2.add(Body(1, 1))
    run(space2, 5)
    check("space usable after", len(space2.bodies) == 2)

    # an exception from a separate callback run by remove() leaves remove()
    # itself, and does not wait for the next step()
    space3 = Space()
    space3.gravity = (0, -900)
    body3, ball3, floor3 = ball_over_floor(space3)

    def parting(arb, sp, data):
        raise KeyError("separate")

    space3.on_collision(1, 2, separate=parting)
    run(space3, 120)
    got = None
    try:
        space3.remove(ball3)
    except KeyError as e:
        got = e
    check("separate exception leaves remove", got is not None)
    check("shape removed anyway", ball3.space is None)
    check("step is clean afterwards", not raises(KeyError, run, space3, 5))


def test_filters():
    def fall(filter_a, filter_b):
        space = Space()
        space.gravity = (0, -900)
        floor = Segment(space.static_body, (-100, 0), (100, 0), 2)
        floor.filter = filter_a
        space.add(floor)
        body = Body(1, 100)
        body.position = (0, 30)
        ball = Circle(body, 10)
        ball.filter = filter_b
        space.add(body, ball)
        run(space, 90)
        return body.position.y

    check("default collides", fall(ShapeFilter(), ShapeFilter()) > 5)
    check("same group passes", fall(ShapeFilter(group=1), ShapeFilter(group=1)) < -5)
    check("other groups collide", fall(ShapeFilter(group=1), ShapeFilter(group=2)) > 5)
    check("mask passes", fall(ShapeFilter(categories=0b01), ShapeFilter(mask=0b10)) < -5)
    check("mask hits", fall(ShapeFilter(categories=0b01), ShapeFilter(mask=0b01)) > 5)
    f = ShapeFilter(group=3, categories=0xF0, mask=0x0F)
    check("filter fields", f.group == 3 and f.categories == 0xF0 and f.mask == 0x0F)
    check("filter big mask", ShapeFilter().categories == 0xFFFFFFFF and ShapeFilter().mask == 0xFFFFFFFF)
    shape = Circle(Body(1, 1), 1)
    shape.filter = f
    check("filter roundtrip", shape.filter == f)


def test_queries():
    space = Space()
    body_a = Body(body_type=Body.STATIC)
    body_a.position = (0, 0)
    near_shape = Circle(body_a, 10)
    body_b = Body(body_type=Body.STATIC)
    body_b.position = (100, 0)
    far_shape = Circle(body_b, 10)
    space.add(body_a, near_shape, body_b, far_shape)
    hit = space.point_query_nearest((30, 0), 100, ShapeFilter())
    check("point query shape", hit is not None and hit.shape is near_shape, hit)
    check("point query distance", near(hit.distance, 20, 0.01), hit.distance)
    check("point query point", near(hit.point.x, 10, 0.01) and near(hit.point.y, 0, 0.01), hit.point)
    check("point query gradient", near(hit.gradient.x, 1, 0.01) or near(hit.gradient.x, -1, 0.01))
    check("point query too far", space.point_query_nearest((500, 500), 10, ShapeFilter()) is None)
    check("point query default filter", space.point_query_nearest((30, 0), 100, ShapeFilter()) is not None)
    inside = space.point_query_nearest((1, 0), 5, ShapeFilter())
    check("point query inside", inside is not None and inside.distance < 0)
    masked = space.point_query_nearest((30, 0), 100, ShapeFilter(mask=0))
    check("point query filtered", masked is None)

    first = space.segment_query_first((-50, 0), (200, 0), 0, ShapeFilter())
    check("segment query shape", first is not None and first.shape is near_shape, first)
    check("segment query point", near(first.point.x, -10, 0.01), first.point)
    check("segment query normal", near(first.normal.x, -1, 0.01), first.normal)
    check("segment query alpha", near(first.alpha, 40 / 250, 0.01), first.alpha)
    check("segment query miss", space.segment_query_first((-50, 50), (200, 50), 0, ShapeFilter()) is None)
    kw = space.segment_query_first((-50, 0), (200, 0), 0, shape_filter=ShapeFilter())
    check("segment query keyword", kw is not None and kw.shape is near_shape)


# --- Space bookkeeping and errors ------------------------------------------------


def test_space():
    space = Space()
    check("iterations default", space.iterations == 10)
    space.iterations = 20
    space.damping = 0.9
    check("space props", space.iterations == 20 and near(space.damping, 0.9, 1e-6))
    check("static body", space.static_body is space.static_body and space.static_body.body_type == Body.STATIC)
    body = Body(1, 1)
    shape = Circle(body, 5)
    space.add(body)
    space.add(shape)
    check("lists", space.bodies == [body] and space.shapes == [shape] and body.space is space and shape.space is space)
    check("add twice", raises(ValueError, space.add, body))
    check("add shape twice", raises(ValueError, space.add, shape))
    other = Space()
    check("add to a second space", raises(ValueError, other.add, body))
    check("add junk", raises(TypeError, space.add, 5))
    check("shape before body", raises(ValueError, space.add, Circle(Body(1, 1), 2)))
    space.remove(shape, body)
    check("removed", space.bodies == [] and space.shapes == [] and body.space is None)
    check("remove twice", raises(ValueError, space.remove, body))
    space.add(body, shape)
    space.add(Body(1, 1))
    check("add several", len(space.bodies) == 2)
    space.step(0)
    check("bad iterations", raises(ValueError, setattr, space, "iterations", 0))
    check("no new attribute", raises(AttributeError, getattr, space, "nothing"))
    check("abstract shape", raises(TypeError, pymunk.Shape))
    check("chipmunk_version", pymunk.chipmunk_version == "7.0.3")
    check("no hardcoded version", not hasattr(pymunk, "version"))


def test_gravity_wakes_sleeping_bodies():
    space = Space()
    space.sleep_time_threshold = 1
    bodies = []
    for i in range(3):
        body = Body(1, 10)
        body.position = (i * 100, 0)
        space.add(body, Circle(body, 1))
        body.sleep()
        bodies.append(body)

    check("all bodies asleep before changing gravity", all(body.is_sleeping for body in bodies))
    space.gravity = (0, -10)
    sleeping = [body.is_sleeping for body in bodies]
    check("gravity wakes all sleeping bodies", sleeping == [False, False, False], sleeping)


# --- Memory ---------------------------------------------------------------------


def build_world(n):
    space = Space()
    space.gravity = (0, -500)
    floor = ground(space)
    parts = []
    last = space.static_body
    for i in range(n):
        body = Body(1, 10)
        body.position = (i * 8, 20 + i)
        shape = Circle(body, 4) if i % 2 else Poly.create_box(body, (6, 6))
        shape.collision_type = i % 3
        space.add(body, shape)
        space.add(PinJoint(last, body, (0, 0), (0, 0)) if i % 5 == 0 else DampedSpring(last, body, (0, 0), (0, 0), 10, 50, 1))
        parts.append((body, shape))
        last = body
    space.on_collision(0, 1, begin=lambda a, s, d: None, separate=lambda a, s, d: None)
    return space, parts


def test_teardown():
    survivors = []
    before = None
    for i in range(50):
        space, parts = build_world(6)
        run(space, 10)
        if i % 7 == 0:
            survivors.append(parts[0])      # a body and shape that outlive their space
        if i % 5 == 0:
            space.remove(parts[1][1])       # one shape taken out first
        del space, parts
        if i % 10 == 9:
            gc.collect()
        if i == 19:
            gc.collect()
            before = gc.mem_free() if hasattr(gc, "mem_free") else None
    gc.collect()
    # what outlived its space still works, and its space is still there
    for body, shape in survivors:
        check("survivor body", body.position.length >= 0 and body.space is not None)
        check("survivor shape", shape.body is body and shape.space is body.space)
        check("survivor space", len(body.space.bodies) == 6)
    survivors.clear()
    gc.collect()
    if before is not None:
        after = gc.mem_free()
        check("no heap growth", after > before - 8192, (before, after))

    # drop in other orders: shapes first, bodies first, the space alone
    space, parts = build_world(4)
    bodies = [p[0] for p in parts]
    del space, parts
    gc.collect()
    check("bodies outlive space", all(b.space is not None for b in bodies))
    del bodies
    gc.collect()

    space, parts = build_world(4)
    shapes = [p[1] for p in parts]
    del space, parts
    gc.collect()
    check("shapes outlive space", all(s.space is not None and s.body is not None for s in shapes))
    del shapes
    gc.collect()

    # a removed object lives on by itself
    space = Space()
    body = Body(1, 1)
    shape = Circle(body, 1)
    space.add(body, shape)
    space.remove(shape, body)
    del space
    gc.collect()
    check("removed object", body.space is None and shape.space is None and shape.body is body)
    body.position = (1, 2)
    check("removed object usable", body.position == Vec2d(1, 2))

    # a shape and body built and never added
    for _ in range(50):
        b = Body(1, 1)
        s = Circle(b, 1)
        j = PinJoint(b, Body(1, 1))
    gc.collect()
    # reaching this line is the check: tearing them down must not crash
    fresh = Space()
    fresh.add(Body(1, 1))
    check("space works after unadded objects are collected", len(fresh.bodies) == 1)


# --- Speed ----------------------------------------------------------------------


def test_bench():
    space = Space()
    space.gravity = (0, -900)
    ground(space)
    floor_l = Segment(space.static_body, (0, 0), (0, 400), 2)
    floor_r = Segment(space.static_body, (200, 0), (200, 400), 2)
    space.add(floor_l, floor_r)
    for i in range(50):
        body = Body(1, pymunk.moment_for_circle(1, 0, 8))
        body.position = (20 + (i % 10) * 16, 20 + (i // 10) * 20)
        shape = Circle(body, 8)
        shape.elasticity = 0.3
        shape.friction = 0.5
        space.add(body, shape)
    run(space, 60)      # let them settle into a pile
    n = 200
    t0 = ticks_us()
    for _ in range(n):
        space.step(1 / 60)
    us = ticks_diff(ticks_us(), t0) / n
    print("50 bodies: %d us per step (%s)" % (us, sys.implementation.name if hasattr(sys, "implementation") else "?"))
    check("bench ran", us > 0)


for name in sorted(n for n in globals() if n.startswith("test_")):
    fn = globals()[name]
    before = len(failures)
    fn()
    print(("ok  " if len(failures) == before else "FAIL"), name)

if failures:
    print("%d checks failed: %s" % (len(failures), ", ".join(failures)))
    sys.exit(1)
print("all pymunk checks passed")
