# SPDX-License-Identifier: MIT
"""Type stub for the pymunk C module: Chipmunk2D physics with desktop pymunk's API."""

from typing import Any, Callable, Iterator, Optional, Sequence, Tuple, Union

__version__: str
version: str
__revision__: str

_Vec = Union["Vec2d", Sequence[float]]
_BB = Tuple[float, float, float, float]

class Vec2d:
    x: float
    y: float
    length: float
    length_squared: float
    angle: float
    angle_degrees: float
    def __init__(self, x: float = 0, y: float = 0) -> None: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> float: ...
    def __iter__(self) -> Iterator[float]: ...
    def __add__(self, other: _Vec) -> Vec2d: ...
    def __sub__(self, other: _Vec) -> Vec2d: ...
    def __mul__(self, other: float) -> Vec2d: ...
    def __truediv__(self, other: float) -> Vec2d: ...
    def __neg__(self) -> Vec2d: ...
    def __eq__(self, other: object) -> bool: ...
    def normalized(self) -> Vec2d: ...
    def perpendicular(self) -> Vec2d: ...
    def dot(self, other: _Vec) -> float: ...
    def cross(self, other: _Vec) -> float: ...
    def rotated(self, angle: float) -> Vec2d: ...
    def rotated_degrees(self, angle: float) -> Vec2d: ...
    def get_distance(self, other: _Vec) -> float: ...
    def get_dist_sqrd(self, other: _Vec) -> float: ...

class ShapeFilter:
    group: int
    categories: int
    mask: int
    def __init__(self, group: int = 0, categories: int = ..., mask: int = ...) -> None: ...

class Body:
    DYNAMIC: int
    KINEMATIC: int
    STATIC: int
    position: _Vec
    velocity: _Vec
    force: _Vec
    angle: float
    angular_velocity: float
    torque: float
    mass: float
    moment: float
    body_type: int
    center_of_gravity: _Vec
    rotation_vector: Vec2d
    kinetic_energy: float
    is_sleeping: bool
    space: Optional[Space]
    def __init__(self, mass: float = 0, moment: float = 0, body_type: int = 0) -> None: ...
    def apply_force_at_local_point(self, force: _Vec, point: _Vec = ...) -> None: ...
    def apply_force_at_world_point(self, force: _Vec, point: _Vec) -> None: ...
    def apply_impulse_at_local_point(self, impulse: _Vec, point: _Vec = ...) -> None: ...
    def apply_impulse_at_world_point(self, impulse: _Vec, point: _Vec) -> None: ...
    def local_to_world(self, v: _Vec) -> Vec2d: ...
    def world_to_local(self, v: _Vec) -> Vec2d: ...
    def velocity_at_local_point(self, point: _Vec) -> Vec2d: ...
    def velocity_at_world_point(self, point: _Vec) -> Vec2d: ...
    def sleep(self) -> None: ...
    def activate(self) -> None: ...

class Shape:
    body: Optional[Body]
    elasticity: float
    friction: float
    mass: float
    density: float
    collision_type: int
    sensor: bool
    filter: ShapeFilter
    surface_velocity: _Vec
    area: float
    center_of_gravity: Vec2d
    moment: float
    bb: _BB
    space: Optional[Space]
    def cache_bb(self) -> _BB: ...

class Circle(Shape):
    radius: float
    offset: _Vec
    def __init__(self, body: Optional[Body], radius: float, offset: _Vec = ...) -> None: ...

class Segment(Shape):
    radius: float
    a: Vec2d
    b: Vec2d
    def __init__(self, body: Optional[Body], a: _Vec, b: _Vec, radius: float) -> None: ...

class Poly(Shape):
    radius: float
    def __init__(
        self,
        body: Optional[Body],
        vertices: Sequence[_Vec],
        transform: Union[None, float, Sequence[float]] = None,
        radius: float = 0,
    ) -> None: ...
    @staticmethod
    def create_box(body: Optional[Body], size: _Vec = ..., radius: float = 0) -> Poly: ...
    def get_vertices(self) -> list[Vec2d]: ...

class Constraint:
    a: Body
    b: Body
    max_force: float
    error_bias: float
    max_bias: float
    collide_bodies: bool
    impulse: float
    space: Optional[Space]

class PinJoint(Constraint):
    anchor_a: Vec2d
    anchor_b: Vec2d
    distance: float
    def __init__(self, a: Body, b: Body, anchor_a: _Vec = ..., anchor_b: _Vec = ...) -> None: ...

class SlideJoint(Constraint):
    anchor_a: Vec2d
    anchor_b: Vec2d
    min: float
    max: float
    def __init__(self, a: Body, b: Body, anchor_a: _Vec, anchor_b: _Vec, min: float, max: float) -> None: ...

class PivotJoint(Constraint):
    anchor_a: Vec2d
    anchor_b: Vec2d
    def __init__(self, a: Body, b: Body, *args: _Vec) -> None: ...

class DampedSpring(Constraint):
    anchor_a: Vec2d
    anchor_b: Vec2d
    rest_length: float
    stiffness: float
    damping: float
    def __init__(
        self, a: Body, b: Body, anchor_a: _Vec, anchor_b: _Vec, rest_length: float, stiffness: float, damping: float
    ) -> None: ...

class SimpleMotor(Constraint):
    rate: float
    def __init__(self, a: Body, b: Body, rate: float) -> None: ...

class Arbiter:
    shapes: Tuple[Shape, Shape]
    normal: Vec2d
    total_impulse: Vec2d
    total_ke: float
    is_first_contact: bool
    is_removal: bool
    restitution: float
    friction: float
    surface_velocity: Vec2d
    process_collision: bool

class PointQueryInfo:
    shape: Shape
    point: Vec2d
    distance: float
    gradient: Vec2d

class SegmentQueryInfo:
    shape: Shape
    point: Vec2d
    normal: Vec2d
    alpha: float

_Callback = Callable[[Arbiter, Space, Any], Optional[bool]]

class CollisionHandler:
    begin: Optional[_Callback]
    pre_solve: Optional[_Callback]
    post_solve: Optional[_Callback]
    separate: Optional[_Callback]
    data: Any

class Space:
    gravity: _Vec
    damping: float
    iterations: int
    collision_persistence: int
    current_time_step: float
    static_body: Body
    bodies: list[Body]
    shapes: list[Shape]
    constraints: list[Constraint]
    def __init__(self) -> None: ...
    def add(self, *objs: Union[Body, Shape, Constraint]) -> None: ...
    def remove(self, *objs: Union[Body, Shape, Constraint]) -> None: ...
    def step(self, dt: float) -> None: ...
    def reindex_static(self) -> None: ...
    def point_query_nearest(
        self, point: _Vec, max_distance: float, shape_filter: Optional[ShapeFilter] = None
    ) -> Optional[PointQueryInfo]: ...
    def segment_query_first(
        self, start: _Vec, end: _Vec, radius: float, shape_filter: Optional[ShapeFilter] = None
    ) -> Optional[SegmentQueryInfo]: ...
    def on_collision(
        self,
        collision_type_a: Optional[int] = None,
        collision_type_b: Optional[int] = None,
        begin: Optional[_Callback] = None,
        pre_solve: Optional[_Callback] = None,
        post_solve: Optional[_Callback] = None,
        separate: Optional[_Callback] = None,
        data: Any = None,
    ) -> None: ...
    def add_collision_handler(self, collision_type_a: int, collision_type_b: int) -> CollisionHandler: ...

def moment_for_circle(mass: float, inner_radius: float, outer_radius: float, offset: _Vec = ...) -> float: ...
def moment_for_segment(mass: float, a: _Vec, b: _Vec, radius: float = 0) -> float: ...
def moment_for_box(mass: float, size: _Vec) -> float: ...
def moment_for_poly(mass: float, vertices: Sequence[_Vec], offset: _Vec = ..., radius: float = 0) -> float: ...
