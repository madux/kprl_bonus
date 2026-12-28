// Plain Node with the real network: jest-expo replaces fetch with a stand-in.
module.exports = {
  rootDir: '..',
  testMatch: ['<rootDir>/e2e/**/*.test.ts'],
  testEnvironment: 'node',
  transform: { '^.+\\.tsx?$': ['babel-jest', { presets: ['babel-preset-expo'], babelrc: false, configFile: false }] },
};
