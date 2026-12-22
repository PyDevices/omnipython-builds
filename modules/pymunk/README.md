# pymunk — 2D physics

```text
t=0.00s  y=20.0
t=0.33s  y=67.5
t=0.67s  y=188.4
t=1.00s  y=179.3
t=1.33s  y=189.3
t=1.67s  y=189.1
t=2.00s  y=189.1
```

`import pymunk` gives MicroPython and CircuitPython 2D rigid-body physics on
Chipmunk2D, with desktop pymunk's API, so a script written for pymunk runs here.

## Install

Name the module when you build:

```bash
python3 build_mp.py --port unix --modules pymunk
```

## Use it

```python
import pymunk

space = pymunk.Space()
space.gravity = (0, 900)

floor = pymunk.Segment(space.static_body, (0, 200), (320, 200), 1)
floor.elasticity = 0.6
space.add(floor)

ball = pymunk.Body(1, pymunk.moment_for_circle(1, 0, 10))
ball.position = (160, 20)
shape = pymunk.Circle(ball, 10)
shape.elasticity = 0.6
space.add(ball, shape)

for tick in range(121):
    if tick % 20 == 0:
        print("t=%.2fs  y=%.1f" % (tick / 60, ball.position.y))
    space.step(1 / 60)
```

The ball falls, bounces once and comes to rest on the floor. Collision
callbacks, filters and queries work like pymunk's:

```python
space.on_collision(1, 2, begin=lambda arbiter, space, data: print("hit"))
hit = space.point_query_nearest((160, 190), 20)       # a PointQueryInfo, or None
```

## What it has

`Vec2d`, `Body`, `Circle`, `Segment`, `Poly` (and `Poly.create_box`),
`ShapeFilter`, `PinJoint`, `SlideJoint`, `PivotJoint`, `DampedSpring`,
`SimpleMotor`, `Space` (`add`, `remove`, `step`, `point_query_nearest`,
`segment_query_first`, `on_collision`, `add_collision_handler`) and the four
`moment_for_*` helpers. [`pymunk.pyi`](pymunk.pyi) lists every property and
argument. The numbers are single precision.

It leaves out `Body.velocity_func` and `position_func`, `Body.shapes` and
`constraints`, `contact_point_set`, reversed operators such as `2 * v`, the
groove, gear, ratchet and rotary joints, transform objects (pass a six-number
tuple), and `ShapeFilter.ALL_MASKS()`. You can't subclass its types in Python.

A callback that raises stops nothing mid-step: the exception comes out of
`space.step()` once the step is done.

## Speed

On the unix port, one `step()` of 50 falling bodies took 27 to 29 µs on the
build machine. [`tests/test_pymunk.py`](tests/test_pymunk.py) prints it. On an
ESP32-P4-WIFI6-Touch-LCD-4B, one step took 0.8 ms with 50 falling balls and
4.2 ms with 200.

## Memory

Dropping a space, its bodies, shapes and constraints in any order, or a soft
reset, frees them safely: the test makes and discards 50 spaces.

When a reservation raises `MemoryError`, the space remains usable. A failed
step reservation leaves the bodies where they were before the step. Adding
or removing several objects processes them in argument order. Changes to
earlier objects stay in effect if a later object fails.

If memory runs out while the collision tree records a shape's neighbours,
adding the shape can still succeed. The next step finds those neighbours
again. Contacts can then be solved in a different order, which can change
rounding.

Each step selects collision candidates before running callbacks. If a callback
changes a shape's filter or cached bounding box, or enables collision through
a constraint, a pair excluded at the start can first collide on the next
step. Exceptions from Python callbacks are raised after the step or removal
finishes.

## Tests

```bash
builds/unix/standard/micropython -X heapsize=16M modules/pymunk/tests/test_pymunk.py
```

[Docs](https://github.com/PyDevices/omnipython-builds/blob/main/docs/reference/modules.md) · [Examples](examples/pymunk_simpletest.py) · [Roadmap](../../ROADMAP.md)

Chipmunk2D is MIT-licensed; its license is in [`vendor/chipmunk/`](vendor/chipmunk/LICENSE.txt).

OmniPython is made by [PyDevices](https://pydevices.com).
