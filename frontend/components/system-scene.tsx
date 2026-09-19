"use client";

import { Canvas, useFrame } from "@react-three/fiber";
import { Html, OrbitControls } from "@react-three/drei";
import { useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { useReducedMotion } from "framer-motion";

type NodeDef = { id: string; label: string; position: [number, number, number]; color: string };

const NODES: NodeDef[] = [
  { id: "orchestrator", label: "LangGraph Orchestrator", position: [0, 0.2, 0], color: "#5eead4" },
  { id: "planner", label: "Planner", position: [0, 2.1, 0], color: "#93c5fd" },
  { id: "coder", label: "Coder", position: [-2.4, 0.2, 0.2], color: "#fbbf24" },
  { id: "tester", label: "Tester", position: [2.4, 0.2, 0.2], color: "#86efac" },
  { id: "reviewer", label: "Reviewer", position: [0, -1.8, 0.1], color: "#c4b5fd" },
  { id: "evaluation", label: "Evaluation Harness", position: [0, -3.2, 0], color: "#fda4af" },
  { id: "sqlite", label: "SQLite Episodic", position: [-2.2, -2.4, -1.2], color: "#67e8f9" },
  { id: "chroma", label: "ChromaDB Semantic", position: [2.2, -2.4, -1.2], color: "#7dd3fc" },
];

function Core({ active }: { active?: string }) {
  const ref = useRef<THREE.Mesh>(null);
  useFrame((_, d) => {
    if (ref.current) ref.current.rotation.y += d * 0.35;
  });
  return (
    <mesh ref={ref} position={[0, 0.2, 0]}>
      <icosahedronGeometry args={[0.55, 1]} />
      <meshStandardMaterial
        color="#5eead4"
        emissive="#134e4a"
        emissiveIntensity={active === "orchestrator" ? 1.4 : 0.6}
        roughness={0.25}
        metalness={0.4}
      />
    </mesh>
  );
}

function AgentNode({ node, active, hovered, onHover }: { node: NodeDef; active?: string; hovered: string | null; onHover: (id: string | null) => void }) {
  const scale = active === node.id || hovered === node.id ? 1.18 : 1;
  return (
    <group position={node.position}>
      <mesh
        scale={scale}
        onPointerOver={() => onHover(node.id)}
        onPointerOut={() => onHover(null)}
      >
        <sphereGeometry args={[0.28, 24, 24]} />
        <meshStandardMaterial color={node.color} emissive={node.color} emissiveIntensity={active === node.id ? 0.9 : 0.25} />
      </mesh>
      {(hovered === node.id || active === node.id) && (
        <Html center distanceFactor={8} style={{ pointerEvents: "none" }}>
          <div className="rounded-md border border-white/20 bg-black/70 px-2 py-1 text-[10px] text-white">{node.label}</div>
        </Html>
      )}
    </group>
  );
}

function Particles() {
  const ref = useRef<THREE.Points>(null);
  const positions = useMemo(() => {
    const arr = new Float32Array(240);
    for (let i = 0; i < 80; i++) {
      arr[i * 3] = (Math.random() - 0.5) * 8;
      arr[i * 3 + 1] = (Math.random() - 0.5) * 7;
      arr[i * 3 + 2] = (Math.random() - 0.5) * 4;
    }
    return arr;
  }, []);
  useFrame((_, d) => {
    if (ref.current) ref.current.rotation.y += d * 0.04;
  });
  return (
    <points ref={ref}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <pointsMaterial size={0.03} color="#94a3b8" transparent opacity={0.55} />
    </points>
  );
}

export function SystemScene({ active }: { active?: string }) {
  const reduce = useReducedMotion();
  const [hovered, setHovered] = useState<string | null>(null);
  const [webgl, setWebgl] = useState(true);

  if (reduce || !webgl) {
    return <SystemFallback active={active} />;
  }

  return (
    <div className="relative h-[420px] w-full overflow-hidden rounded-2xl border border-border bg-[#070b12]">
      <Canvas
        camera={{ position: [0, 0.4, 8], fov: 42 }}
        onCreated={({ gl }) => {
          if (!gl.capabilities.isWebGL2 && !gl.getContext()) setWebgl(false);
        }}
        onError={() => setWebgl(false)}
      >
        <color attach="background" args={["#070b12"]} />
        <ambientLight intensity={0.45} />
        <pointLight position={[4, 4, 4]} intensity={40} color="#99f6e4" />
        <pointLight position={[-4, -2, 3]} intensity={20} color="#93c5fd" />
        <gridHelper args={[12, 12, "#1e293b", "#111827"]} position={[0, -3.6, 0]} />
        <Particles />
        <Core active={active} />
        {NODES.filter((n) => n.id !== "orchestrator").map((n) => (
          <AgentNode key={n.id} node={n} active={active} hovered={hovered} onHover={setHovered} />
        ))}
        <OrbitControls enablePan={false} minDistance={5} maxDistance={12} autoRotate={!reduce} autoRotateSpeed={0.6} />
      </Canvas>
      <p className="pointer-events-none absolute bottom-3 left-4 text-xs text-slate-400">
        Orbit to inspect architecture · hover nodes for labels
      </p>
    </div>
  );
}

export function SystemFallback({ active }: { active?: string }) {
  return (
    <div className="grid h-[420px] place-items-center rounded-2xl border border-border bg-card p-6">
      <div className="text-center text-sm text-muted-foreground">
        <p className="mb-4 font-medium text-foreground">2D architecture fallback</p>
        <pre className="overflow-auto text-left font-mono text-[11px] leading-5">
{`        PLANNER${active === "planner" ? " ●" : ""}
           ↓
CODER ← ORCHESTRATOR → TESTER
           ↓
        REVIEWER
           ↓
      EVALUATION
           ↓
   SQLite + ChromaDB`}
        </pre>
      </div>
    </div>
  );
}
