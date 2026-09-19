"use client";

import { Canvas, useFrame } from "@react-three/fiber";
import { Html } from "@react-three/drei";
import { useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { useReducedMotion } from "framer-motion";
import { useTheme } from "next-themes";

export type CameraView = "overview" | "workflow" | "memory" | "evaluation";

const CAMERAS: Record<CameraView, [number, number, number]> = {
  overview: [0, 2.4, 9.2],
  workflow: [0, 1.2, 6.4],
  memory: [-5.4, 2.2, 6],
  evaluation: [5.2, 2, 6.2],
};

const NODES = [
  { id: "core", label: "LangGraph", role: "Orchestration core", pos: [0, 0.4, 0] as [number, number, number], shape: "knot" },
  { id: "planner", label: "Planner", role: "Structured plan", pos: [-2.4, 1.6, 0.4] as [number, number, number], shape: "box" },
  { id: "coder", label: "Coder", role: "Writes files", pos: [2.4, 1.6, 0.4] as [number, number, number], shape: "brackets" },
  { id: "tester", label: "Tester", role: "Runs pytest", pos: [-2.4, -1.3, 0.5] as [number, number, number], shape: "check" },
  { id: "reviewer", label: "Reviewer", role: "Inspects files", pos: [2.4, -1.3, 0.5] as [number, number, number], shape: "lens" },
  { id: "fastapi", label: "FastAPI", role: "Gateway", pos: [0, 2.6, -0.6] as [number, number, number], shape: "gate" },
  { id: "sqlite", label: "SQLite", role: "Episodic memory", pos: [-3.8, 0.1, -1.2] as [number, number, number], shape: "cylinder" },
  { id: "chroma", label: "ChromaDB", role: "Semantic memory", pos: [-3.8, -1.4, -1.2] as [number, number, number], shape: "cluster" },
  { id: "evaluation", label: "Evaluation", role: "PASS / FAIL", pos: [0, -2.4, 0.2] as [number, number, number], shape: "shield" },
  { id: "github", label: "GitHub", role: "Optional repo", pos: [3.7, 0.2, -1.1] as [number, number, number], shape: "repo" },
  { id: "llm", label: "LLM", role: "Provider", pos: [3.7, -1.3, -1.1] as [number, number, number], shape: "orb" },
];

const FLOW: Record<string, [string, string]> = {
  planner: ["fastapi", "planner"],
  coder: ["planner", "coder"],
  tester: ["coder", "tester"],
  reviewer: ["tester", "reviewer"],
  evaluation: ["reviewer", "evaluation"],
  memory: ["sqlite", "core"],
};

function NodeMesh({
  node,
  active,
  failed,
  onSelect,
}: {
  node: (typeof NODES)[number];
  active: boolean;
  failed: boolean;
  onSelect: (id: string) => void;
}) {
  const ref = useRef<THREE.Group>(null);
  useFrame((_, d) => {
    if (ref.current && active) ref.current.rotation.y += d * 0.8;
  });
  const color = failed ? "#b45309" : active ? "#d6c7a1" : "#7d8794";
  return (
    <group ref={ref} position={node.pos} onClick={(e) => { e.stopPropagation(); onSelect(node.id); }}>
      {node.shape === "knot" && (
        <mesh>
          <torusKnotGeometry args={[0.55, 0.14, 80, 10]} />
          <meshStandardMaterial color={color} metalness={0.35} roughness={0.35} wireframe={active} />
        </mesh>
      )}
      {node.shape === "box" && (
        <mesh>
          <boxGeometry args={[0.7, 0.9, 0.18]} />
          <meshStandardMaterial color={color} roughness={0.45} metalness={0.2} />
        </mesh>
      )}
      {node.shape === "brackets" && (
        <mesh>
          <octahedronGeometry args={[0.42, 0]} />
          <meshStandardMaterial color={color} roughness={0.3} metalness={0.4} />
        </mesh>
      )}
      {node.shape === "check" && (
        <mesh rotation={[Math.PI / 2, 0, 0]}>
          <torusGeometry args={[0.32, 0.08, 8, 24]} />
          <meshStandardMaterial color={color} />
        </mesh>
      )}
      {node.shape === "lens" && (
        <mesh>
          <sphereGeometry args={[0.32, 24, 16]} />
          <meshStandardMaterial color={color} transparent opacity={0.75} metalness={0.6} roughness={0.15} />
        </mesh>
      )}
      {node.shape === "gate" && (
        <mesh>
          <cylinderGeometry args={[0.22, 0.22, 0.9, 12]} />
          <meshStandardMaterial color={color} />
        </mesh>
      )}
      {node.shape === "cylinder" && (
        <mesh>
          <cylinderGeometry args={[0.28, 0.28, 0.7, 20]} />
          <meshStandardMaterial color={color} />
        </mesh>
      )}
      {node.shape === "cluster" && (
        <group>
          {[0, 1, 2].map((i) => (
            <mesh key={i} position={[Math.cos(i) * 0.22, i * 0.12 - 0.12, Math.sin(i) * 0.22]}>
              <icosahedronGeometry args={[0.14, 0]} />
              <meshStandardMaterial color={color} />
            </mesh>
          ))}
        </group>
      )}
      {node.shape === "shield" && (
        <mesh>
          <coneGeometry args={[0.38, 0.7, 5]} />
          <meshStandardMaterial color={color} metalness={0.3} roughness={0.4} />
        </mesh>
      )}
      {node.shape === "repo" && (
        <mesh>
          <boxGeometry args={[0.55, 0.7, 0.4]} />
          <meshStandardMaterial color={color} />
        </mesh>
      )}
      {node.shape === "orb" && (
        <mesh>
          <dodecahedronGeometry args={[0.3, 0]} />
          <meshStandardMaterial color={color} emissive={active ? "#8a7a55" : "#000"} emissiveIntensity={active ? 0.4 : 0} />
        </mesh>
      )}
      <Html position={[0, 0.7, 0]} center distanceFactor={12}>
        <div className="pointer-events-none rounded bg-background/80 px-1.5 py-0.5 text-[10px] text-foreground shadow-sm">
          {node.label}
        </div>
      </Html>
    </group>
  );
}

function FlowLine({ from, to, active, fail }: { from: [number, number, number]; to: [number, number, number]; active: boolean; fail: boolean }) {
  const geom = useMemo(() => new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(...from), new THREE.Vector3(...to)]), [from, to]);
  return (
    <lineSegments geometry={geom}>
      <lineBasicMaterial color={fail ? "#b45309" : active ? "#d6c7a1" : "#6b7280"} transparent opacity={active ? 0.9 : 0.25} />
    </lineSegments>
  );
}

function Scene({
  active,
  failed,
  view,
  onSelect,
}: {
  active?: string;
  failed?: boolean;
  view: CameraView;
  onSelect: (id: string) => void;
}) {
  const cam = useRef<THREE.Group>(null);
  useFrame((state) => {
    const target = CAMERAS[view];
    state.camera.position.lerp(new THREE.Vector3(...target), 0.06);
    state.camera.lookAt(0, 0, 0);
  });
  const pair = active ? FLOW[active.toLowerCase()] : undefined;
  return (
    <group ref={cam}>
      <ambientLight intensity={0.45} />
      <directionalLight position={[4, 6, 5]} intensity={0.7} />
      {pair && (
        <FlowLine
          from={(NODES.find((n) => n.id === pair[0])?.pos || [0, 0, 0]) as [number, number, number]}
          to={(NODES.find((n) => n.id === pair[1])?.pos || [0, 0, 0]) as [number, number, number]}
          active
          fail={!!failed}
        />
      )}
      {NODES.map((n) => (
        <NodeMesh key={n.id} node={n} active={active?.toLowerCase() === n.id} failed={!!failed && n.id === "evaluation"} onSelect={onSelect} />
      ))}
    </group>
  );
}

export function CommandCenterScene({
  active,
  failed,
  interactive = true,
}: {
  active?: string;
  failed?: boolean;
  interactive?: boolean;
}) {
  const reduce = useReducedMotion();
  const { resolvedTheme } = useTheme();
  const [view, setView] = useState<CameraView>("overview");
  const [selected, setSelected] = useState<(typeof NODES)[number] | null>(null);
  const [webgl, setWebgl] = useState(true);
  const dark = resolvedTheme !== "light";

  if (reduce || !webgl) {
    return (
      <div className="rounded-xl border border-border bg-card/80 p-4 text-sm">
        <p className="font-medium">LangGraph command center</p>
        <p className="mt-2 text-muted-foreground">Planner → Coder → Tester → Reviewer → Evaluation, with SQLite and ChromaDB memory.</p>
      </div>
    );
  }

  return (
    <div className="relative overflow-hidden rounded-xl border border-border bg-card/60">
      <div className="absolute right-3 top-3 z-10 flex flex-wrap gap-1">
        {(["overview", "workflow", "memory", "evaluation"] as CameraView[]).map((v) => (
          <button
            key={v}
            type="button"
            className={`rounded-md px-2 py-1 text-[11px] ${view === v ? "bg-muted text-foreground" : "text-muted-foreground"}`}
            onClick={() => setView(v)}
          >
            {v}
          </button>
        ))}
      </div>
      <div className={interactive ? "h-[420px]" : "h-[280px]"}>
        <Canvas
          camera={{ position: CAMERAS.overview, fov: 42 }}
          dpr={[1, 1.6]}
          gl={{ alpha: true, antialias: true }}
          onCreated={({ gl }) => gl.setClearColor(dark ? 0x0c0e12 : 0xf6f3ee, 0)}
          onError={() => setWebgl(false)}
        >
          <Scene active={active} failed={failed} view={view} onSelect={(id) => setSelected(NODES.find((n) => n.id === id) || null)} />
        </Canvas>
      </div>
      {selected && (
        <div className="border-t border-border bg-background/90 p-3 text-sm">
          <p className="font-semibold">{selected.label}</p>
          <p className="text-muted-foreground">{selected.role}</p>
          {active && <p className="mt-1 text-xs">Active signal: {active}</p>}
        </div>
      )}
    </div>
  );
}
