"use client";

import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { useReducedMotion } from "framer-motion";

function Lattice() {
  const group = useRef<THREE.Group>(null);
  const knot = useRef<THREE.Mesh>(null);

  const lines = useMemo(() => {
    const pts: THREE.Vector3[] = [];
    const nodes = [
      [0, 1.4, 0],
      [-1.8, 0.2, 0.4],
      [1.8, 0.2, 0.4],
      [0, -1.2, 0.2],
      [0, -2.2, 0],
      [-1.5, -1.6, -0.8],
      [1.5, -1.6, -0.8],
    ];
    const pairs = [
      [0, 1],
      [0, 2],
      [1, 3],
      [2, 3],
      [3, 4],
      [4, 5],
      [4, 6],
      [1, 5],
      [2, 6],
    ];
    for (const [a, b] of pairs) {
      pts.push(new THREE.Vector3(...nodes[a]), new THREE.Vector3(...nodes[b]));
    }
    return new THREE.BufferGeometry().setFromPoints(pts);
  }, []);

  useFrame((_, delta) => {
    if (group.current) group.current.rotation.y += delta * 0.04;
    if (knot.current) knot.current.rotation.x += delta * 0.03;
  });

  return (
    <group ref={group}>
      <mesh ref={knot} position={[0, 0.1, 0]}>
        <torusKnotGeometry args={[0.85, 0.18, 96, 12]} />
        <meshStandardMaterial
          color="#6b7280"
          wireframe
          transparent
          opacity={0.35}
          roughness={0.8}
          metalness={0.2}
        />
      </mesh>
      <lineSegments geometry={lines}>
        <lineBasicMaterial color="#9aa3af" transparent opacity={0.28} />
      </lineSegments>
      {[
        [0, 1.4, 0],
        [-1.8, 0.2, 0.4],
        [1.8, 0.2, 0.4],
        [0, -1.2, 0.2],
        [0, -2.2, 0],
      ].map((p, i) => (
        <mesh key={i} position={p as [number, number, number]}>
          <octahedronGeometry args={[0.08, 0]} />
          <meshStandardMaterial color="#7c8794" roughness={0.5} metalness={0.3} />
        </mesh>
      ))}
    </group>
  );
}

export function WallpaperScene() {
  const reduce = useReducedMotion();
  const [webgl, setWebgl] = useState(true);

  if (reduce || !webgl) {
    return <div className="wallpaper-fallback" aria-hidden />;
  }

  return (
    <div className="pointer-events-none fixed inset-0 -z-10 overflow-hidden" aria-hidden>
      <div className="wallpaper-fallback absolute inset-0" />
      <Canvas
        camera={{ position: [0, 0.2, 7.2], fov: 38 }}
        dpr={[1, 1.5]}
        gl={{ alpha: true, antialias: true, powerPreference: "low-power" }}
        onCreated={({ gl }) => {
          gl.setClearColor(0x000000, 0);
        }}
        onError={() => setWebgl(false)}
      >
        <fog attach="fog" args={["#0f1115", 6, 14]} />
        <ambientLight intensity={0.35} />
        <directionalLight position={[3, 4, 5]} intensity={0.45} color="#c5cdd6" />
        <Lattice />
      </Canvas>
      <div className="absolute inset-0 bg-background/80 dark:bg-background/72" />
    </div>
  );
}

export function ArchitectureDiagram({ active }: { active?: string }) {
  const steps = ["Planner", "Coder", "Tester", "Reviewer", "Evaluation"];
  return (
    <ol className="flex flex-wrap items-center gap-2 text-sm">
      {steps.map((step, i) => (
        <li key={step} className="flex items-center gap-2">
          <span
            className={`rounded-md border px-2.5 py-1 ${
              active?.toLowerCase() === step.toLowerCase()
                ? "border-foreground/40 bg-muted text-foreground"
                : "border-border text-muted-foreground"
            }`}
          >
            {step}
          </span>
          {i < steps.length - 1 && <span className="text-muted-foreground/50">→</span>}
        </li>
      ))}
    </ol>
  );
}
