// What the capture library is asked for (milestone 15): the PNG is 1080 x 1350 px on every phone.
// react-native-view-shot takes pixels on Android and points on iOS (drawn at the device scale).
import { describe, expect, it, jest } from '@jest/globals';
import { PixelRatio, Platform } from 'react-native';

import { captureSize, DeviceShareIO, IMAGE_PX } from './io';

describe('captureSize', () => {
  it('asks Android for 1080 x 1350 pixels whatever its density', () => {
    for (const r of [1.5, 2, 2.625, 3, 3.5]) expect(captureSize('android', r)).toEqual(IMAGE_PX);
  });
  it('asks iOS for the points that come to 1080 x 1350 pixels at its scale', () => {
    expect(captureSize('ios', 3)).toEqual({ width: 360, height: 450 });
    expect(captureSize('ios', 2)).toEqual({ width: 540, height: 675 });
    for (const r of [1, 2, 3]) {
      const s = captureSize('ios', r);
      expect([s.width * r, s.height * r]).toEqual([1080, 1350]);
    }
  });
  it('never divides by a missing scale', () => {
    expect(captureSize('ios', 0)).toEqual(IMAGE_PX);
  });
});

describe('DeviceShareIO.capture', () => {
  const asked = async (os: 'ios' | 'android', ratio: number) => {
    const shot = jest.requireMock('react-native-view-shot') as { captureRef: jest.Mock };
    shot.captureRef.mockClear();
    const os0 = Platform.OS;
    const ratio0 = PixelRatio.get;
    Platform.OS = os;
    PixelRatio.get = () => ratio;
    try {
      await new DeviceShareIO().capture({ current: null });
    } finally {
      Platform.OS = os0;
      PixelRatio.get = ratio0;
    }
    return shot.captureRef.mock.calls[0][1];
  };
  it('passes the platform\'s size to the capture', async () => {
    expect(await asked('ios', 3)).toEqual({ format: 'png', quality: 1, result: 'tmpfile', width: 360, height: 450 });
    expect(await asked('ios', 2)).toEqual({ format: 'png', quality: 1, result: 'tmpfile', width: 540, height: 675 });
    expect(await asked('android', 2.625)).toEqual({ format: 'png', quality: 1, result: 'tmpfile', width: 1080, height: 1350 });
  });
});
