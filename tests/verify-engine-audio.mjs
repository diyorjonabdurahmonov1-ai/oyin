import { readFile, stat } from 'node:fs/promises';

const files = [
  'assets/audio/engine/loop_0.wav',
  'assets/audio/engine/loop_1_0.wav',
  'assets/audio/engine/loop_2_0.wav',
  'assets/audio/engine/loop_3_0.wav',
  'assets/audio/engine/loop_4_0.wav',
  'assets/audio/engine/loop_5_0.wav'
];

for (const path of files) {
  const [buffer, info] = await Promise.all([readFile(path), stat(path)]);
  if (buffer.toString('ascii', 0, 4) !== 'RIFF' ||
      buffer.toString('ascii', 8, 12) !== 'WAVE') {
    throw new Error(path + ': not a valid RIFF/WAVE audio file');
  }

  // The bundled source clips use a standard PCM/float WAV container.
  const format = buffer.readUInt16LE(20);
  const channels = buffer.readUInt16LE(22);
  const sampleRate = buffer.readUInt32LE(24);
  const bitsPerSample = buffer.readUInt16LE(34);
  if (![1, 3].includes(format)) throw new Error(path + ': unsupported WAV encoding ' + format);
  if (channels < 1 || channels > 2) throw new Error(path + ': expected mono or stereo audio');
  if (sampleRate < 22050) throw new Error(path + ': sample rate is too low (' + sampleRate + ' Hz)');
  if (![16, 24, 32].includes(bitsPerSample)) throw new Error(path + ': unsupported sample depth ' + bitsPerSample);
  if (info.size < 20000 || info.size > 500000) {
    throw new Error(path + ': implausible sample size (' + info.size + ' bytes)');
  }

  console.log('ENGINE WAV OK:', path, channels + 'ch', sampleRate + 'Hz', bitsPerSample + '-bit', Math.round(info.size / 1024) + ' KB');
}

const credits = await readFile('assets/ASSET-CREDITS.md', 'utf8');
for (const required of ['OpenGameArt', 'CC0', 'loop_0.wav', 'loop_5_0.wav']) {
  if (!credits.includes(required)) throw new Error('Engine-audio attribution is missing: ' + required);
}

console.log('PASS: six recorded CC0 vehicle engine RPM loops and their attribution are present.');
