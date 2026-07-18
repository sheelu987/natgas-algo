import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'co.rachialgo.app',
  appName: 'Rachi Algo Console',
  webDir: 'build',
  // For production: build the React app first (yarn build) and let Capacitor bundle the static assets.
  // For staged remote-server deploys (live updates without app re-submit), uncomment server.url:
  // server: {
  //   url: 'https://app.rachialgo.com',
  //   cleartext: false,
  // },
  ios: {
    contentInset: 'always',
    backgroundColor: '#000000',
  },
  android: {
    backgroundColor: '#000000',
    allowMixedContent: false,
  },
  plugins: {
    SplashScreen: {
      launchShowDuration: 1500,
      launchAutoHide: true,
      backgroundColor: '#000000',
      androidSplashResourceName: 'splash',
      androidScaleType: 'CENTER_CROP',
      showSpinner: true,
      spinnerColor: '#f59e0b',
    },
    StatusBar: {
      style: 'dark',
      backgroundColor: '#000000',
    },
  },
};

export default config;
