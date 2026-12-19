import { Component, Suspense, useRef, type ReactNode } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { MeshDistortMaterial, Sphere } from "@react-three/drei";
import type { Mesh } from "three";

interface GeminiOrbProps {
  /** Pixel width/height of the canvas (it's always square). */
  size?: number;
  className?: string;
}

function AnimatedBlob() {
  const meshRef = useRef<Mesh>(null);
  useFrame((_, delta) => {
    if (!meshRef.current) return;
    meshRef.current.rotation.x += delta * 0.15;
    meshRef.current.rotation.y += delta * 0.22;
  });
  return (
    <Sphere ref={meshRef} args={[1, 64, 64]}>
      <MeshDistortMaterial
        color="#6366F1"
        distort={0.45}
        speed={1.8}
        roughness={0.2}
        metalness={0.25}
      />
    </Sphere>
  );
}

function OrbCanvas({ size, className }: { size: number; className: string }) {
  return (
    <div className={className} style={{ width: size, height: size }}>
      <Canvas
        dpr={[1, 1.5]}
        gl={{ antialias: true, alpha: true }}
        // The blob reaches ~1.45 units from its centre once distorted; at
        // z=4 a 45° camera sees ±1.66, so the edges never get cut off.
        camera={{ position: [0, 0, 4], fov: 45 }}
      >
        <ambientLight intensity={0.7} />
        <directionalLight position={[2, 2, 2]} intensity={1.1} color="#ffffff" />
        <directionalLight position={[-2, -1, -2]} intensity={0.6} color="#10B981" />
        <Suspense fallback={null}>
          <AnimatedBlob />
        </Suspense>
      </Canvas>
    </div>
  );
}

function StaticFallback({ size, className }: { size: number; className: string }) {
  return (
    <div
      className={`rounded-full bg-gradient-to-br from-accent to-verified ${className}`}
      style={{ width: size, height: size }}
    />
  );
}

/** Catches WebGL/context-creation failures so this flourish never breaks the page. */
class OrbBoundary extends Component<
  { children: ReactNode; fallback: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

/**
 * Small animated gradient blob (three.js via react-three-fiber) used as a
 * decorative brand mark on the empty-chat hero and as a "thinking" indicator
 * while a response streams. Falls back to a plain static gradient circle
 * when the user prefers reduced motion or WebGL fails to initialize — the
 * 3D flourish is cosmetic and must never block or break the chat UI.
 */
export default function GeminiOrb({ size = 96, className = "" }: GeminiOrbProps) {
  const prefersReducedMotion =
    typeof window !== "undefined" &&
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

  const fallback = <StaticFallback size={size} className={className} />;

  if (prefersReducedMotion) {
    return fallback;
  }

  return (
    <OrbBoundary fallback={fallback}>
      <OrbCanvas size={size} className={className} />
    </OrbBoundary>
  );
}
