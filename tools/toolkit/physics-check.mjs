import * as THREE from 'three';
import Ammo from 'ammo.js';
import assert from 'node:assert/strict';
import {writeFileSync} from 'node:fs';
const config=new Ammo.btDefaultCollisionConfiguration(), dispatcher=new Ammo.btCollisionDispatcher(config);
const world=new Ammo.btDiscreteDynamicsWorld(dispatcher,new Ammo.btDbvtBroadphase(),new Ammo.btSequentialImpulseConstraintSolver(),config);
world.setGravity(new Ammo.btVector3(0,-9.81,0));
const scene=new THREE.Scene();
scene.add(new THREE.HemisphereLight(0xdce8ff,0x6a4934,2));
const camera=new THREE.PerspectiveCamera(42,9/16,0.01,100);camera.position.set(3,2.5,4);camera.lookAt(0,0.6,0);
function box(name,xyz,dimensions,mass,color){
 const mesh=new THREE.Mesh(new THREE.BoxGeometry(...dimensions),new THREE.MeshStandardMaterial({color}));
 mesh.name=name;mesh.position.set(...xyz);scene.add(mesh);
 const shape=new Ammo.btBoxShape(new Ammo.btVector3(...dimensions.map(v=>v/2)));
 const t=new Ammo.btTransform();t.setIdentity();t.setOrigin(new Ammo.btVector3(...xyz));
 const motion=new Ammo.btDefaultMotionState(t),inertia=new Ammo.btVector3(0,0,0);
 if(mass)shape.calculateLocalInertia(mass,inertia);
 const body=new Ammo.btRigidBody(new Ammo.btRigidBodyConstructionInfo(mass,motion,shape,inertia));
 body.setFriction(.8);body.setRestitution(.08);world.addRigidBody(body);
 return {mesh,body,dimensions};
}
box('counter',[0,-.10,0],[4,.2,3],0,0x8c6b4d);
const props=[box('juice-carton',[-.65,1.4,0],[.24,.38,.24],.3,0xf08c1c),box('calculator',[.16,1.8,0],[.35,.06,.52],.25,0x30383e),box('clipboard',[.9,2.2,0],[.28,.045,.43],.18,0x966739)];
const t=new Ammo.btTransform(), traces=[], minima=Object.fromEntries(props.map(p=>[p.mesh.name,Infinity]));
for(let frame=0;frame<240;frame++){
 for(let sub=0;sub<4;sub++) world.stepSimulation(1/240,1,1/240);
 scene.updateMatrixWorld(true);
 for(const p of props){
   p.body.getMotionState().getWorldTransform(t);const a=t.getOrigin(),q=t.getRotation();
   p.mesh.position.set(a.x(),a.y(),a.z());p.mesh.quaternion.set(q.x(),q.y(),q.z(),q.w());
   p.mesh.updateMatrixWorld(true);
   const bounds=new THREE.Box3().setFromObject(p.mesh);
   minima[p.mesh.name]=Math.min(minima[p.mesh.name],bounds.min.y);
   assert(Number.isFinite(bounds.min.y)); assert(bounds.min.y>-.008,'prop penetrated counter');
   if(frame%4===0)traces.push({frame,name:p.mesh.name,position:p.mesh.position.toArray(),quaternion:p.mesh.quaternion.toArray()});
 }
}
const resting=props.map(p=>({name:p.mesh.name,lowest:minima[p.mesh.name],finalBottom:new THREE.Box3().setFromObject(p.mesh).min.y,speed:p.body.getLinearVelocity().length()}));
for(const p of resting){assert(Math.abs(p.finalBottom)<.015,'prop did not settle on surface');assert(p.speed<.01,'prop did not settle');}
writeFileSync('physics-result.json',JSON.stringify({frames:240,props:resting,three:THREE.REVISION,ammo:'0.0.10',traces},null,2));
console.log(JSON.stringify({frames:240,props:resting,three:THREE.REVISION},null,2));
