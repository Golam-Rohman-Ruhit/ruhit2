import { useMemo, useRef } from 'react'
import { Canvas, useFrame } from '@react-three/fiber'
import * as THREE from 'three'

export type OrbState = 'idle' | 'thinking' | 'speaking' | 'listening'

const vertexShader = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec2 vUv;
  uniform float uTime;
  uniform float uPulse;

  // cheap 3D noise for surface shimmer
  float hash(vec3 p) { return fract(sin(dot(p, vec3(127.1, 311.7, 74.7))) * 43758.5453); }
  float noise(vec3 p) {
    vec3 i = floor(p); vec3 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float n = mix(
      mix(mix(hash(i + vec3(0,0,0)), hash(i + vec3(1,0,0)), f.x),
          mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
      mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x),
          mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z);
    return n;
  }

  void main() {
    vUv = uv;
    vNormal = normalize(normalMatrix * normal);
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    vView = normalize(-mv.xyz);

    float n = noise(position * 3.0 + uTime * 0.6);
    float displacement = (n - 0.5) * 0.06 * (1.0 + uPulse * 2.0);
    vec3 displaced = position + normal * displacement;

    gl_Position = projectionMatrix * modelViewMatrix * vec4(displaced, 1.0);
  }
`

const fragmentShader = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec2 vUv;
  uniform float uTime;
  uniform float uPulse;
  uniform vec3 uColorCore;
  uniform vec3 uColorGlow;

  void main() {
    float fresnel = pow(1.0 - max(dot(vNormal, vView), 0.0), 2.2);
    float bands = 0.5 + 0.5 * sin(vUv.y * 90.0 + uTime * 4.0);
    float rings = smoothstep(0.35, 0.5, abs(sin(vUv.x * 40.0 + uTime)));
    float energy = fresnel * (1.6 + uPulse * 1.8) + bands * 0.12 + rings * 0.08;

    vec3 color = mix(uColorCore, uColorGlow, fresnel);
    color += uColorGlow * energy * 0.6;
    gl_FragColor = vec4(color, clamp(energy, 0.0, 1.0));
  }
`

function CoreOrb({ state, level }: { state: OrbState; level: number }) {
  const mat = useRef<THREE.ShaderMaterial>(null!)
  const mesh = useRef<THREE.Mesh>(null!)

  const uniforms = useMemo(
    () => ({
      uTime: { value: 0 },
      uPulse: { value: 0 },
      uColorCore: { value: new THREE.Color('#ff7a18') },
      uColorGlow: { value: new THREE.Color('#ffc46b') },
    }),
    [],
  )

  useFrame((_, delta) => {
    const target =
      state === 'speaking'
        ? 1.0 + level * 1.4
        : state === 'listening'
        ? 0.3 + level * 0.6
        : state === 'thinking'
        ? 0.55
        : 0.12
    uniforms.uTime.value += delta * (state === 'idle' ? 0.5 : 1.4)
    uniforms.uPulse.value += (target - uniforms.uPulse.value) * Math.min(1, delta * 5)
    if (mesh.current) {
      const spin =
        state === 'thinking' ? 1.1 : state === 'speaking' ? 0.5 : state === 'listening' ? 0.3 : 0.18
      mesh.current.rotation.y += delta * spin
      const s = 1 + uniforms.uPulse.value * 0.08
      mesh.current.scale.setScalar(s)
    }
    if (mat.current) mat.current.uniformsNeedUpdate = true
  })

  return (
    <mesh ref={mesh}>
      <icosahedronGeometry args={[1.35, 40]} />
      <shaderMaterial
        ref={mat}
        uniforms={uniforms}
        vertexShader={vertexShader}
        fragmentShader={fragmentShader}
        transparent
        blending={THREE.AdditiveBlending}
        depthWrite={false}
      />
    </mesh>
  )
}

function WireframeShell({ state }: { state: OrbState }) {
  const ref = useRef<THREE.Mesh>(null!)
  useFrame((_, delta) => {
    const spin = state === 'thinking' ? 0.9 : 0.25
    ref.current.rotation.y += delta * spin
    ref.current.rotation.x -= delta * spin * 0.35
  })
  return (
    <mesh ref={ref}>
      <icosahedronGeometry args={[1.75, 2]} />
      <meshBasicMaterial color="#ff8a2b" wireframe transparent opacity={0.22} />
    </mesh>
  )
}

function PulsingRings({ state, level }: { state: OrbState; level: number }) {
  const group = useRef<THREE.Group>(null!)
  useFrame(({ clock }) => {
    const t = clock.getElapsedTime()
    const boost = state === 'speaking' ? 1 + level * 0.6 : 1
    group.current.children.forEach((child, i) => {
      const mesh = child as THREE.Mesh
      const scale = 2.0 + i * 0.35 + Math.sin(t * (1.2 + i * 0.4)) * 0.06 * boost
      mesh.scale.setScalar(scale)
      const material = mesh.material as THREE.MeshBasicMaterial
      material.opacity =
        (0.16 - i * 0.035) * (state === 'idle' ? 0.7 : 1.4) * (1 + level * 0.5)
    })
  })
  return (
    <group ref={group}>
      {[0, 1, 2].map((i) => (
        <mesh key={i} rotation={[Math.PI / 2 + i * 0.12, i * 0.2, 0]}>
          <torusGeometry args={[1, 0.006, 8, 160]} />
          <meshBasicMaterial color="#ffab5e" transparent opacity={0.16} />
        </mesh>
      ))}
    </group>
  )
}

function Particles({ state, level }: { state: OrbState; level: number }) {
  const points = useRef<THREE.Points>(null!)
  const count = 900

  const positions = useMemo(() => {
    const arr = new Float32Array(count * 3)
    for (let i = 0; i < count; i++) {
      const r = 2.1 + Math.random() * 1.4
      const theta = Math.random() * Math.PI * 2
      const phi = Math.acos(2 * Math.random() - 1)
      arr[i * 3] = r * Math.sin(phi) * Math.cos(theta)
      arr[i * 3 + 1] = r * Math.cos(phi) * 0.7
      arr[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta)
    }
    return arr
  }, [])

  useFrame((_, delta) => {
    const speed = state === 'thinking' ? 0.35 : 0.1
    points.current.rotation.y += delta * speed
    points.current.rotation.x += delta * speed * 0.2
    const mat = points.current.material as THREE.PointsMaterial
    mat.size = 0.018 + level * 0.03
  })

  return (
    <points ref={points}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <pointsMaterial
        color="#ff9a3c"
        size={0.02}
        transparent
        opacity={0.65}
        blending={THREE.AdditiveBlending}
        depthWrite={false}
      />
    </points>
  )
}

export function Orb({
  state,
  level,
}: {
  state: OrbState
  level: number
}) {
  return (
    <Canvas
      camera={{ position: [0, 0, 6.2], fov: 45 }}
      gl={{ antialias: true, alpha: true }}
      dpr={[1, 2]}
    >
      <ambientLight intensity={0.2} />
      <CoreOrb state={state} level={level} />
      <WireframeShell state={state} />
      <PulsingRings state={state} level={level} />
      <Particles state={state} level={level} />
    </Canvas>
  )
}
