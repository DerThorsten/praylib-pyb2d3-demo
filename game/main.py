"""Bridge Builder: a small game with praylib (drawing, input, raygui) and pyb2d3 (physics).

Build a bridge while the world stands still, then send ever heavier vehicles over it.
Runs natively (`python main.py`) and in the browser (`python -m praylib.deploy`).
"""

import math

import praylib as pr
import pyb2d3 as b2d
from praylib import gui

W, H, PANEL = 1100, 650, 220  # window, width of the menu panel on the left
GRID = 1.0  # new nodes are grid points
SNAP = 0.4  # distance to snap to an existing node
MAX_LENGTH = 4.0  # road / beam reach in x and in y (ropes can be any length)
GROUND, ROAD, CAR = 0x0001, 0x0002, 0x0004  # vehicles only touch ground and road
STEP, SUBSTEPS = 1 / 60, 5  # the physics time step
WATER = -7.0  # water level

# name: (thickness, density, strength in N, price per m, color)
MATERIALS = {
    "road": (0.15, 2.0, 1500.0, 200, (133, 87, 50, 255)),  # vehicles drive on it
    "beam": (0.08, 1.0, 1500.0, 100, (100, 115, 130, 255)),  # pushes and pulls
    "rope": (0.03, 0.0, 1500.0, 50, (215, 170, 60, 255)),  # only pulls
}
TOOLS = [*MATERIALS, "erase"]
SPEEDS = ["x1", "x2", "x4"]  # how fast the test runs

# name: (top edge of the left cliff, top edge of the right cliff,
#        rocks in the gap: (x, top, half width))
LEVELS = {
    "The gap": ((-8.0, 0.0), (8.0, 0.0), []),
    "The wide gap": ((-12.0, 0.0), (12.0, 0.0), [(0.0, -3.0, 1.0)]),
    "The climb": ((-8.0, 0.0), (8.0, 4.0), []),
}

# name: (boxes: (half width, half height, center), density, wheel x positions,
#        wheel radius, motor torque, color)
VEHICLES = {
    "car": ([(1.2, 0.3, (0.0, 0.0))], 6.0, (-0.8, 0.8), 0.4, 60.0, (220, 20, 60, 255)),
    "truck": (
        [(2.0, 0.35, (0.0, 0.0)), (0.6, 0.5, (1.4, 0.85))],
        7.5, (-1.4, 0.0, 1.4), 0.45, 200.0, (255, 140, 0, 255),
    ),
    "tank": (
        [(2.2, 0.4, (0.0, 0.0)), (1.0, 0.35, (-0.3, 0.75)), (1.1, 0.08, (1.6, 0.8))],
        13.0, (-1.8, -0.9, 0.0, 0.9, 1.8), 0.35, 400.0, (85, 107, 47, 255),
    ),
}

DARK = (40, 40, 45, 255)


def distance(p, q):
    return math.hypot(q[0] - p[0], q[1] - p[1])


def span(p, q):
    """the larger of the x and y distances: beams reach a square, diagonals are longer"""
    return max(abs(q[0] - p[0]), abs(q[1] - p[1]))


def flip(p):
    """box2d world (y up) -> drawing coordinates (y down)"""
    return (float(p[0]), -float(p[1]))


def load_color(load):
    """load (force / strength) 0 .. 1 -> green .. yellow .. red"""
    load = min(max(load, 0.0), 1.0)
    return (int(255 * min(1.0, 2 * load)), int(255 * min(1.0, 2 - 2 * load)), 0, 255)


def capsule(p, q, radius, color):
    """a thick line with round ends, in drawing coordinates"""
    pr.draw_line_ex(p, q, 2 * radius, color)
    pr.draw_circle_v(p, radius, color)
    pr.draw_circle_v(q, radius, color)


class DebugDraw(b2d.DebugDraw):
    """box2d's debug drawing with praylib: what the physics engine really sees.
    Called by `world.draw` inside the 2d camera mode; `px` is the size of a pixel."""

    def __init__(self):
        super().__init__()
        self.px = 0.05
        self.strings = []  # drawn later, in screen coordinates
        self.draw_shapes = True
        self.draw_joints = True
        self.drawing_bounds = b2d.aabb((-1000, -1000), (1000, 1000))

    @staticmethod
    def color(hex_color, alpha=255):
        c = int(hex_color)
        return ((c >> 16) & 0xFF, (c >> 8) & 0xFF, c & 0xFF, alpha)

    def draw_polygon(self, points, color):
        pts = [flip(p) for p in points]
        for a, b in zip(pts, pts[1:] + pts[:1]):
            pr.draw_line_ex(a, b, 1.5 * self.px, self.color(color))

    def draw_solid_polygon(self, transform, points, radius, color):
        world = [transform.transform_point(p) for p in points]
        pr.draw_triangle_fan([flip(p) for p in world], self.color(color, 90))
        self.draw_polygon(world, color)

    def draw_circle(self, center, radius, color):
        pr.draw_ring(flip(center), radius - 1.5 * self.px, radius, 0, 360, 24, self.color(color))

    def draw_solid_circle(self, transform, radius, color):
        center = flip(transform.p)
        pr.draw_circle_v(center, radius, self.color(color, 90))
        self.draw_circle(transform.p, radius, color)
        self.draw_segment(transform.p, transform.transform_point((radius, 0.0)), color)

    def draw_solid_capsule(self, p1, p2, radius, color):
        capsule(flip(p1), flip(p2), radius, self.color(color, 90))
        self.draw_segment(p1, p2, color)

    def draw_segment(self, p1, p2, color):
        pr.draw_line_ex(flip(p1), flip(p2), 1.5 * self.px, self.color(color))

    def draw_transform(self, transform):
        for axis, color in (((0.5, 0.0), pr.RED), ((0.0, 0.5), pr.GREEN)):
            end = flip(transform.transform_point(axis))
            pr.draw_line_ex(flip(transform.p), end, 1.5 * self.px, color)

    def draw_point(self, p, size, color):
        pr.draw_circle_v(flip(p), 0.5 * size * self.px, self.color(color))

    def draw_string(self, p, string, color):
        self.strings.append((flip(p), string, self.color(color)))

    def draw_aabb(self, aabb, color):
        (x0, y0), (x1, y1) = aabb.lower_bound, aabb.upper_bound
        self.draw_polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], color)


class Game:
    def __init__(self):
        self.world = b2d.World(gravity=(0, -10))
        self.anchor_body = self.world.create_static_body(position=(0, 0))
        self.debug_draw = DebugDraw()
        self.camera = pr.Camera2D(offset=(PANEL + (W - PANEL) / 2, H / 2), zoom=1)

        # what the menus change
        self.screen = "menu"  # or "game"
        self.tool = 0  # index into TOOLS
        self.weight = 1.0  # vehicle weight factor
        self.speed = 0  # index into SPEEDS
        self.show_stress = True
        self.show_debug = False
        self.show_grid = True

        self.start = self.cursor = None  # the beam being dragged: start node, end point
        self.parts, self.joints, self.members, self.vehicle = [], [], [], []
        self.building = True
        self.result = None  # "won" / "fell" (shown as a dialog), then "seen"
        self.time = self.accumulator = 0.0
        self.terrain = None
        self.set_level(0)

    # ---- the level ----

    def set_level(self, index):
        """the cliffs, rocks and anchor points of a level, no bridge"""
        self.to_build_mode()
        self.level = index
        if self.terrain is not None:
            self.terrain.destroy()
        self.left, self.right, rocks = list(LEVELS.values())[index]
        self.terrain = self.world.create_static_body(position=(0.0, 0.0))
        ground = b2d.shape_def(material=b2d.surface_material(friction=0.8))
        self.ground_boxes, self.walls, anchors = [], [], []  # boxes: (x, top, half width)
        for (x, y), side in ((self.left, -1.0), (self.right, 1.0)):
            # a cliff down to y = -10 with a wall at its far end; anchors on the face
            # and on the top (e.g. for tower braces)
            self.ground_boxes.append((x + side * 6.0, y, 6.0))
            self.walls.append((x + side * 11.7, y))
            self.terrain.create_shape(ground, b2d.box(0.3, 1.0, center=(x + side * 11.7, y + 1.0)))
            anchors += [(x, y), (x, y - 2.0), (x, y - 4.0)]
            anchors += [(x + side * 2.0, y), (x + side * 4.0, y)]
        for x, top, half in rocks:
            self.ground_boxes.append((x, top, half))
            anchors += [(x - half, top), (x + half, top)]
        for x, top, half in self.ground_boxes:
            self.terrain.create_shape(
                ground, b2d.box(half, 0.5 * (top + 10.0), center=(x, 0.5 * (top - 10.0)))
            )
        self.fixed = anchors
        self.nodes, self.beams = list(self.fixed), []

        # the camera shows the whole level; zoom: pixels per meter
        high = max(self.left[1], self.right[1])
        width = self.right[0] - self.left[0] + 16.0
        self.camera.zoom = min((W - PANEL) / width, H / (high + 18.0))
        self.camera.target = (0.0, -(high - 2.0) / 2)

    def cost(self):
        return sum(
            MATERIALS[name][3] * distance(self.nodes[a], self.nodes[b]) for a, b, name in self.beams
        )

    # ---- building ----

    def node_at(self, point):
        k = min(range(len(self.nodes)), key=lambda k: distance(self.nodes[k], point))
        return k if distance(self.nodes[k], point) < SNAP else None

    def add_node(self, point):
        k = self.node_at(point)
        if k is None:
            self.nodes.append(point)
            k = len(self.nodes) - 1
        return k

    def end_point(self, point):
        """a beam ends on a node or a grid point, at most MAX_LENGTH away in x and in y
        (ropes: any)"""
        limit = math.inf if TOOLS[self.tool] == "rope" else MAX_LENGTH
        start = self.nodes[self.start]
        k = self.node_at(point)
        if k is not None and span(start, self.nodes[k]) <= limit:
            return self.nodes[k]
        scale = min(1.0, limit / max(span(start, point), 1e-6))
        x, y = (start[i] + scale * (point[i] - start[i]) for i in (0, 1))
        grid = (round(x / GRID) * GRID, round(y / GRID) * GRID)
        return grid if span(start, grid) <= limit else (x, y)

    def blocked(self, p, q):
        """does the beam from p to q run inside a cliff or a rock? (along their
        surface is fine: the anchors are there)"""
        for k in range(17):
            x, y = (p[i] + k / 16 * (q[i] - p[i]) for i in (0, 1))
            for cx, top, half in self.ground_boxes:
                if abs(x - cx) < half - 0.01 and y < top - 0.01:
                    return True
        return False

    def erase(self, p):
        """erase the beam at the point p"""

        def gap(beam):  # distance of p to the beam's segment
            (ax, ay), (bx, by) = self.nodes[beam[0]], self.nodes[beam[1]]
            dx, dy = bx - ax, by - ay
            t = ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)
            t = min(max(t, 0.0), 1.0)
            return distance(p, (ax + t * dx, ay + t * dy))

        beam = min(self.beams, key=gap, default=None)
        if beam is not None and gap(beam) < SNAP:
            self.beams.remove(beam)
            # and the nodes (joints) no beam uses any more (not the anchors)
            used = {k for a, b, _ in self.beams for k in (a, b)}
            keep = [k for k in range(len(self.nodes)) if k < len(self.fixed) or k in used]
            index = {old: new for new, old in enumerate(keep)}
            self.nodes = [self.nodes[k] for k in keep]
            self.beams = [(index[a], index[b], name) for a, b, name in self.beams]

    def clear(self):
        self.to_build_mode()
        self.nodes, self.beams = list(self.fixed), []

    def handle_mouse(self):
        """build with the mouse: drag from a node; the erase tool / right click erases"""
        x, y = pr.get_screen_to_world_2d(pr.get_mouse_position(), self.camera)
        mouse = (x, -y)
        self.hover = self.node_at(mouse)
        if pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT) and pr.get_mouse_x() > PANEL:
            if TOOLS[self.tool] == "erase":
                self.erase(mouse)
            else:
                self.start = self.hover
        if pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_RIGHT):
            self.erase(mouse)
        if self.start is not None:
            self.cursor = self.end_point(mouse)
            if pr.is_mouse_button_released(pr.MOUSE_BUTTON_LEFT):
                # (released over the menu or inside the ground: cancelled)
                inside = self.blocked(self.nodes[self.start], self.cursor)
                if pr.get_mouse_x() > PANEL and not inside:
                    end = self.add_node(self.cursor)
                    if end != self.start:
                        self.beams.append((self.start, end, TOOLS[self.tool]))
                self.start = self.cursor = None

    # ---- testing ----

    def to_build_mode(self):
        for body in self.parts + self.vehicle:
            body.destroy()  # with its joints
        self.parts, self.joints, self.members, self.vehicle = [], [], [], []
        self.building = True
        self.result = None
        self.start = self.cursor = self.hover = None

    def to_test_mode(self):
        """a small body per free node, a body per beam pinned to its two nodes, a
        distance joint per rope; then a car on the left cliff"""
        self.to_build_mode()
        self.building = False
        no_contacts = b2d.make_filter(category_bits=ROAD, mask_bits=0)
        node_bodies = []
        for k, node in enumerate(self.nodes):
            if k < len(self.fixed):
                node_bodies.append(self.anchor_body)
                continue
            body = self.world.create_dynamic_body(position=node)
            # about the mass of a beam: very light bodies between heavy ones make the
            # solver jitter (and the joint forces spike)
            node_def = b2d.shape_def(density=20.0, filter=no_contacts)
            body.create_shape(node_def, b2d.circle(radius=0.15))
            node_bodies.append(body)
            self.parts.append(body)

        # joints: (joint, strength, body + local point to draw it at (pins only));
        # members: (body, local point, body, local point, joint indices, material) for
        # drawing every road / beam / rope (and its load)
        for a, b, name in self.beams:
            thickness, density, strength, _, _ = MATERIALS[name]
            p, q = self.nodes[a], self.nodes[b]
            body_p, body_q = node_bodies[a], node_bodies[b]
            if name == "rope":
                length = distance(p, q)
                joint = self.world.create_distance_joint(
                    body_a=body_p,
                    body_b=body_q,
                    local_anchor_a=body_p.local_point(p),
                    local_anchor_b=body_q.local_point(q),
                    length=length,
                    enable_spring=True,  # no spring force (hertz 0): slack ...
                    enable_limit=True,  # ... up to its length
                    min_length=0.0,
                    max_length=length,
                )
                self.joints.append((joint, strength, None, None))
                ends = (body_p, body_p.local_point(p), body_q, body_q.local_point(q))
                self.members.append((*ends, [len(self.joints) - 1], name))
                continue
            half = 0.5 * distance(p, q)
            body = self.world.create_dynamic_body(
                position=((p[0] + q[0]) / 2, (p[1] + q[1]) / 2),
                rotation=b2d.make_rot(math.atan2(q[1] - p[1], q[0] - p[0])),
            )
            # only the road carries the vehicles; its top is on the line between the
            # nodes (flush with the cliffs, no bump)
            road = name == "road"
            offset = -thickness if road else 0.0
            body.create_shape(
                b2d.shape_def(
                    density=density,
                    filter=b2d.make_filter(category_bits=ROAD, mask_bits=CAR if road else 0),
                    material=b2d.surface_material(friction=0.8),
                ),
                b2d.capsule((-half, offset), (half, offset), thickness),
            )
            self.parts.append(body)
            for node_body, point in ((body_p, p), (body_q, q)):  # pinned to both nodes
                joint = self.world.create_revolute_joint(
                    body_a=node_body,
                    body_b=body,
                    local_anchor_a=node_body.local_point(point),
                    local_anchor_b=body.local_point(point),
                )
                self.joints.append((joint, strength, body, body.local_point(point)))
            ids = [len(self.joints) - 2, len(self.joints) - 1]
            self.members.append((body, (-half, offset), body, (half, offset), ids, name))
        self.stress = [0.0] * len(self.joints)
        self.next_vehicle = 0
        self.send_vehicle()

    def send_vehicle(self):
        """the next (heavier) vehicle starts on the left cliff, driving to the right"""
        for body in self.vehicle:
            body.destroy()
        boxes, density, wheels, r, torque, _ = list(VEHICLES.values())[self.next_vehicle]
        vehicle_filter = b2d.make_filter(category_bits=CAR, mask_bits=GROUND | ROAD)
        x, ground = self.left[0] - 4.0, self.left[1]
        body = self.world.create_dynamic_body(position=(x, ground + r + boxes[0][1] + 0.1))
        body_def = b2d.shape_def(density=self.weight * density, filter=vehicle_filter)
        for hx, hy, center in boxes:
            body.create_shape(body_def, b2d.box(hx, hy, center=center))
        wheel_def = b2d.shape_def(
            density=2.0 * self.weight,
            filter=vehicle_filter,
            material=b2d.surface_material(friction=0.9),
        )
        self.vehicle = [body]
        for dx in wheels:
            wheel = self.world.create_dynamic_body(position=(x + dx, ground + r))
            wheel.create_shape(wheel_def, b2d.circle(radius=r))
            self.world.create_revolute_joint(
                body_a=body,
                body_b=wheel,
                local_anchor_a=body.local_point(wheel.position),
                enable_motor=True,
                motor_speed=-2.0 / r,  # clockwise: 2 m/s to the right
                max_motor_torque=self.weight * torque,
            )
            self.vehicle.append(wheel)
        self.next_vehicle += 1

    def step(self):
        """one physics step: joints break when their force exceeds their strength"""
        self.world.step(STEP, SUBSTEPS)
        for k, (joint, strength, _, _) in enumerate(self.joints):
            if joint.is_valid:
                force = joint.constraint_force
                self.stress[k] = math.hypot(force.x, force.y) / strength
                if self.stress[k] > 1.0:
                    joint.destroy()
            else:
                self.stress[k] = 1.0  # broken: shown red
        p = self.vehicle[0].position
        if p.y < WATER:
            self.result = self.result or "fell"
        elif p.x > self.right[0] + 4.0:  # made it across: room for the next one
            if self.next_vehicle < len(VEHICLES):
                self.send_vehicle()
            else:
                self.result = self.result or "won"

    def update(self, dt):
        self.time += dt
        self.hover = None
        if self.screen == "game" and self.building:
            self.handle_mouse()
        elif not self.building:
            # (sped up: more physics steps per frame, the steps stay the same)
            self.accumulator += min(dt, 0.1) * int(SPEEDS[self.speed][1:])
            while self.accumulator >= STEP:
                self.accumulator -= STEP
                self.step()

    # ---- drawing ----

    def draw_world(self):
        """everything in world coordinates (inside the 2d camera mode)"""
        px = 1.0 / self.camera.zoom  # the size of a pixel
        # the cliffs and rocks with grass on top, the walls at the far ends
        for x, top, half in self.ground_boxes:
            pr.draw_rectangle_rec((x - half, -top, 2 * half, 40.0), (112, 84, 62, 255))
            pr.draw_rectangle_rec((x - half, -top + 0.35, 2 * half, 0.5), (96, 72, 54, 255))
            pr.draw_rectangle_rec((x - half, -top, 2 * half, 0.35), (86, 160, 70, 255))
        for x, top in self.walls:
            pr.draw_rectangle_rec((x - 0.3, -top - 2.0, 0.6, 2.0), (120, 120, 125, 255))

        if self.building:
            if self.show_grid:  # the grid points a new beam can end on
                low, high = min(self.left[1], self.right[1]), max(self.left[1], self.right[1])
                for i in range(int(self.left[0] / GRID) - 4, int(self.right[0] / GRID) + 5):
                    for j in range(int((low - 5.0) / GRID), int((high + 6.0) / GRID) + 1):
                        pr.draw_rectangle_rec(
                            (i * GRID - px, -j * GRID - px, 2 * px, 2 * px), (255, 255, 255, 110)
                        )
            for a, b, name in self.beams:
                self.draw_member(self.nodes[a], self.nodes[b], name, MATERIALS[name][4])
            if self.start is not None:
                start = self.nodes[self.start]  # red: not possible, it is inside the ground
                color = pr.RED if self.blocked(start, self.cursor) else MATERIALS[TOOLS[self.tool]][4]
                self.draw_member(start, self.cursor, TOOLS[self.tool], pr.fade(color, 0.6))
            for k, node in enumerate(self.nodes):
                color = (210, 50, 50, 255) if k < len(self.fixed) else pr.RAYWHITE
                pr.draw_circle_v(flip(node), 0.22 if k == self.hover else 0.16, DARK)
                pr.draw_circle_v(flip(node), 0.11, color)
        else:
            stress = self.show_stress
            for body_p, p, body_q, q, ids, name in self.members:
                if name == "rope" and not self.joints[ids[0]][0].is_valid:
                    continue  # a torn rope is gone
                load = sum(self.stress[k] for k in ids) / len(ids)
                color = load_color(load) if stress else MATERIALS[name][4]
                self.draw_member(body_p.world_point(p), body_q.world_point(q), name, color, 0.0)
            for (joint, _, body, local), load in zip(self.joints, self.stress):
                if body is not None and joint.is_valid:  # the pins
                    point = flip(body.world_point(local))
                    pr.draw_circle_v(point, 0.14, DARK)
                    pr.draw_circle_v(point, 0.09, load_color(load) if stress else pr.LIGHTGRAY)
            self.draw_vehicle()

        if self.show_debug:
            self.debug_draw.px = px
            self.world.draw(self.debug_draw)

        # the water, with a few waves
        for k in range(-40, 40):
            wave = 0.08 * math.sin(2.0 * self.time + k)
            pr.draw_rectangle_rec((k, -WATER + wave, 1.0, 40.0), (40, 110, 190, 150))

    def draw_member(self, p, q, name, color, road_offset=None):
        """a road / beam / rope between the world points p and q"""
        thickness = MATERIALS[name][0]
        if road_offset is None:  # the road's top is on the line between its nodes
            road_offset = thickness if name == "road" else 0.0
        (px, py), (qx, qy) = flip(p), flip(q)
        p, q = (px, py + road_offset), (qx, qy + road_offset)
        if name != "rope":
            capsule(p, q, thickness + 0.04, DARK)
        capsule(p, q, max(thickness, 0.06), color)  # (a rope: thicker than it is)

    def draw_vehicle(self):
        boxes, _, _, r, _, color = list(VEHICLES.values())[self.next_vehicle - 1]
        body, *wheels = self.vehicle
        for hx, hy, (cx, cy) in boxes:
            for grow, c in ((0.05, DARK), (0.0, color)):  # an outline, then the box
                hx_, hy_ = hx + grow, hy + grow
                corners = ((-hx_, -hy_), (hx_, -hy_), (hx_, hy_), (-hx_, hy_))
                points = [flip(body.world_point((cx + x, cy + y))) for x, y in corners]
                pr.draw_triangle_fan(points, c)
        for wheel in wheels:
            center = flip(wheel.position)
            pr.draw_circle_v(center, r, DARK)
            pr.draw_circle_v(center, 0.55 * r, pr.LIGHTGRAY)
            pr.draw_line_ex(center, flip(wheel.world_point((0.55 * r, 0.0))), 0.06, DARK)

    def draw(self):
        pr.clear_background(pr.SKYBLUE)
        pr.draw_rectangle_gradient_v(0, 0, W, H, (90, 160, 230, 255), (205, 232, 250, 255))
        pr.draw_circle(W - 110, 90, 45, (255, 244, 200, 255))  # the sun
        for k in range(4):  # drifting clouds
            x = (k * 330 + 12 * self.time * (1 + 0.3 * k)) % (W + 300) - 150
            for dx, dy, radius in ((0, 0, 26), (28, -10, 30), (60, 0, 24)):
                pr.draw_circle(int(x + dx), 70 + 45 * (k % 3) + dy, radius, (255, 255, 255, 200))

        with pr.mode_2d_ctx(self.camera):
            self.draw_world()
        for (x, y), text, color in self.debug_draw.strings:
            sx, sy = pr.get_world_to_screen_2d((x, y), self.camera)
            pr.draw_text(text, int(sx), int(sy), 10, color)
        self.debug_draw.strings.clear()

        if self.screen == "menu":
            self.draw_menu()
            return
        self.draw_hud()
        dialog = self.result in ("won", "fell")
        if dialog:
            gui.lock()  # the dialog is modal
        self.draw_panel()
        gui.unlock()
        if dialog:
            self.draw_result()

    # ---- the ui (raygui) ----

    def draw_hud(self):
        x = PANEL + 15
        if self.building:
            text = "Drag from a dot to build. Right click (or the erase tool) removes."
        else:
            name = list(VEHICLES)[self.next_vehicle - 1]
            text = f"Vehicle {self.next_vehicle} / {len(VEHICLES)}: the {name}"
            if self.show_stress:  # the legend of the stress colors
                peak = max((s for (j, *_), s in zip(self.joints, self.stress) if j.is_valid), default=0)
                pr.draw_text(f"stress (max {100 * peak:.0f}%)", W - 200, H - 52, 10, DARK)
                for k in range(180):
                    pr.draw_rectangle(W - 200 + k, H - 38, 1, 12, load_color(k / 180))
                pr.draw_rectangle_lines(W - 200, H - 38, 180, 12, DARK)
                pr.draw_text("0%", W - 200, H - 22, 10, DARK)
                pr.draw_text("breaks", W - 54, H - 22, 10, DARK)
        pr.draw_text(text, x, 12, 20, DARK)

    def draw_panel(self):
        gui.panel((0, 0, PANEL, H), None)
        x, w = 12, PANEL - 24
        gui.label((x, 10, w, 30), "BRIDGE BUILDER")
        gui.label((x, 36, w, 20), f"Level {self.level + 1}: {list(LEVELS)[self.level]}")
        gui.line((x, 62, w, 10), None)

        if not self.building:
            gui.disable()  # no building while testing
        gui.label((x, 78, w, 20), "Material")
        half = (w - 4) / 2
        _, self.tool = gui.toggle_group((x, 102, half, 32), "road;beam\nrope;erase", self.tool)
        gui.label((x, 180, w, 20), f"Cost: ${self.cost():,.0f}")
        if gui.button((x, 206, w, 30), gui.icon_text(gui.ICON_BIN, "Clear")):
            self.clear()
        gui.enable()

        gui.line((x, 246, w, 10), None)
        gui.label((x, 260, w, 20), f"Vehicle weight: x{self.weight:.1f}")
        _, self.weight = gui.slider_bar((x, 284, w, 20), None, None, self.weight, 0.5, 3.0)
        self.weight = round(self.weight, 1)
        if self.building:
            if gui.button((x, 316, w, 44), gui.icon_text(gui.ICON_PLAYER_PLAY, "Test")):
                self.to_test_mode()
        elif gui.button((x, 316, w, 44), gui.icon_text(gui.ICON_TOOLS, "Build")):
            self.to_build_mode()

        gui.label((x, 368, 60, 26), "Speed")
        third = (w - 60 - 8) / 3
        _, self.speed = gui.toggle_group((x + 60, 368, third, 26), ";".join(SPEEDS), self.speed)

        gui.line((x, 404, w, 10), None)
        gui.label((x, 418, w, 20), "View")
        _, self.show_stress = gui.check_box((x, 444, 20, 20), "Stress", self.show_stress)
        _, self.show_debug = gui.check_box((x, 472, 20, 20), "Physics debug draw", self.show_debug)
        _, self.show_grid = gui.check_box((x, 500, 20, 20), "Grid", self.show_grid)

        # (in the browser the page scales the canvas to the screen; natively the
        # window would only get a larger, empty frame)
        if pr.is_web() and gui.button((x, H - 78, w, 30), "Fullscreen"):
            pr.toggle_fullscreen()
        if gui.button((x, H - 42, w, 30), gui.icon_text(gui.ICON_BURGER_MENU, "Levels")):
            self.to_build_mode()
            self.screen = "menu"

    def draw_menu(self):
        pr.draw_rectangle(0, 0, W, H, (20, 30, 50, 150))
        w, h = 420, 150 + 50 * len(LEVELS)
        x, y = (W - w) / 2, (H - h) / 2
        gui.panel((x, y, w, h), None)
        title = "BRIDGE BUILDER"
        pr.draw_text(title, int(x + (w - pr.measure_text(title, 40)) / 2), int(y + 20), 40, DARK)
        gui.label((x + 30, y + 70, w - 60, 20), "Build a bridge, then send a car,")
        gui.label((x + 30, y + 90, w - 60, 20), "a truck and a tank over it.")
        for k, name in enumerate(LEVELS):
            if gui.button((x + 30, y + 125 + 50 * k, w - 60, 40), f"{k + 1}. {name}"):
                if k != self.level:  # (the level being built keeps its bridge)
                    self.set_level(k)
                self.screen = "game"

    def draw_result(self):
        won = self.result == "won"
        name = list(VEHICLES)[self.next_vehicle - 1]
        last = self.level == len(LEVELS) - 1
        w, h = 360, 150
        x, y = PANEL + (W - PANEL - w) / 2, 120
        if gui.window_box((x, y, w, h), "Bridge holds!" if won else "Bridge failed"):
            self.result = "seen"  # closed: keep watching
        message = "All vehicles made it across." if won else f"The {name} fell into the water."
        gui.label((x + 20, y + 40, w - 40, 30), message)
        action = "Menu" if last else "Next level"
        if gui.button((x + 20, y + 95, w - 40, 36), action if won else "Fix the bridge"):
            if not won:
                self.to_build_mode()
            elif last:
                self.to_build_mode()
                self.screen = "menu"
            else:
                self.set_level(self.level + 1)


pr.init_window(W, H, "Bridge Builder - praylib + pyb2d3")
pr.set_target_fps(60)
gui.set_style(gui.DEFAULT, gui.TEXT_SIZE, 16)  # (the default font is made for 10)
gui.set_style(gui.DEFAULT, gui.TEXT_SPACING, 2)
game = Game()


def frame(dt):
    game.update(dt)
    with pr.drawing_ctx():
        game.draw()


pr.set_main_loop_callback(frame)
