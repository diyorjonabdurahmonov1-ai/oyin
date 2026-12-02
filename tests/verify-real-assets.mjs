import { readFile, readdir, stat } from 'node:fs/promises';
import { join } from 'node:path';

function u32(b, offset) { return b.readUInt32LE(offset); }
function readGlbJson(buffer, name) {
  if (buffer.toString('ascii', 0, 4) !== 'glTF') throw new Error(name + ': not a binary glTF file');
  if (u32(buffer, 4) !== 2) throw new Error(name + ': expected glTF 2.0');
  const jsonLength = u32(buffer, 12);
  const jsonType = u32(buffer, 16);
  if (jsonType !== 0x4e4f534a) throw new Error(name + ': first GLB chunk is not JSON');
  return JSON.parse(buffer.toString('utf8', 20, 20 + jsonLength).replace(/\\0+$/g, '').trim());
}

const peopleDir = 'assets/people';
const people = (await readdir(peopleDir)).filter(name => name.toLowerCase().endsWith('.glb')).sort();
if (people.length < 8) throw new Error('Expected at least eight exported people GLBs; found ' + people.length);

for (const file of people) {
  const path = join(peopleDir, file);
  const [buffer, info] = await Promise.all([readFile(path), stat(path)]);
  const json = readGlbJson(buffer, file);
  if (!json.skins?.length) throw new Error(file + ': character is not rigged (no glTF skin)');
  if (!json.animations?.length) throw new Error(file + ': no animation clips were exported');
  if (!json.meshes?.length) throw new Error(file + ': no mesh data');
  if (info.size < 150_000) throw new Error(file + ': suspiciously small GLB (' + info.size + ' bytes)');
  console.log('PERSON OK:', file, Math.round(info.size / 1024 / 1024 * 10) / 10 + ' MB',
    json.meshes.length + ' meshes,', json.skins.length + ' skins,', json.animations.length + ' animation clips');
}

const vehiclePath = 'assets/vehicles/spectral_gt_rs.glb';
const [vehicleBuffer, vehicleInfo] = await Promise.all([readFile(vehiclePath), stat(vehiclePath)]);
const vehicleJson = readGlbJson(vehicleBuffer, vehiclePath);
if (!vehicleJson.meshes?.length || !vehicleJson.materials?.length) throw new Error('Vehicle GLB is missing mesh/material data');
if (vehicleInfo.size < 1_000_000) throw new Error('Vehicle GLB is suspiciously small');
const nodes = vehicleJson.nodes || [];
const wheelNames = nodes.map(n => n.name || '').filter(n => /^(Front|Rear)_(Left|Right)_(Tire|Brake_Disc|Spoke|Hub)/i.test(n));
if (!wheelNames.some(n => n.startsWith('Front_Left_Tire')) ||
    !wheelNames.some(n => n.startsWith('Rear_Right_Tire'))) {
  throw new Error('Expected named independent wheel components in the vehicle GLB');
}
console.log('VEHICLE OK:', Math.round(vehicleInfo.size / 1024 / 1024 * 10) / 10 + ' MB',
  vehicleJson.meshes.length + ' meshes,', vehicleJson.materials.length + ' materials,', wheelNames.length + ' wheel components');

const credits = await readFile('assets/ASSET-CREDITS.md', 'utf8');
for (const required of ['Ara 3D Gen', 'CC0', 'Spectral GT RS', 'MIT', 'mocap.cs.cmu.edu', 'NSF EIA-0196217']) {
  if (!credits.includes(required)) throw new Error('Asset credits are missing: ' + required);
}
console.log('PASS: real downloadable GLB assets and credits verified.');
