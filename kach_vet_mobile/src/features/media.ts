/** Photos are made small on the phone before they are sent (data costs money). */
import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';
import { fileSource } from '../api/client';
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';
import { Alert } from 'react-native';

async function choose(videos: boolean): Promise<ImagePicker.ImagePickerAsset | null> {
  const camera = await new Promise<boolean | null>((done) =>
    Alert.alert('Add', undefined, [
      { text: 'Take a photo', onPress: () => done(true) },
      { text: 'Choose from phone', onPress: () => done(false) },
      { text: 'Cancel', style: 'cancel', onPress: () => done(null) },
    ], { cancelable: true, onDismiss: () => done(null) }),
  );
  if (camera === null) return null;
  if (camera && !(await ImagePicker.requestCameraPermissionsAsync()).granted) {
    Alert.alert('Camera is off', 'Allow the camera in your phone settings to take photos.');
    return null;
  }
  const options: ImagePicker.ImagePickerOptions = { mediaTypes: videos ? ['images', 'videos'] : ['images'], quality: 0.8 };
  const result = camera ? await ImagePicker.launchCameraAsync(options) : await ImagePicker.launchImageLibraryAsync(options);
  return result.canceled ? null : result.assets[0];
}

async function shrink(asset: ImagePicker.ImagePickerAsset, width: number, base64: boolean) {
  const context = ImageManipulator.manipulate(asset.uri);
  if (asset.width > width) context.resize({ width });
  const image = await context.renderAsync();
  return image.saveAsync({ compress: 0.7, format: SaveFormat.JPEG, base64 });
}

/** A profile or animal photo, as the JSON endpoints take it. */
export async function pickPhoto(): Promise<string | null> {
  const asset = await choose(false);
  return asset ? ((await shrink(asset, 1024, true)).base64 ?? null) : null;
}

/** A photo or video as a multipart upload. */
export async function pickFile(videos = false): Promise<FormData | null> {
  const asset = await choose(videos);
  if (!asset) return null;
  const video = asset.type === 'video';
  const uri = video ? asset.uri : (await shrink(asset, 1600, false)).uri;
  const form = new FormData();
  form.append('file', {
    uri,
    name: video ? asset.fileName ?? 'video.mp4' : 'photo.jpg',
    type: video ? asset.mimeType ?? 'video/mp4' : 'image/jpeg',
  } as unknown as Blob);
  return form;
}

/** A private PDF: fetched with the sign-in token, then handed to whatever app can show it. */
export async function openPdf(path: string, name: string) {
  const { uri, headers } = fileSource(path);
  const file = await File.downloadFileAsync(uri, new File(Paths.cache, name), { headers, idempotent: true });
  await Sharing.shareAsync(file.uri, { mimeType: 'application/pdf' });
}
