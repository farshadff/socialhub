const socialHubProxy = {
  '/api/v1/': {
    target: process.env.SOCIALHUB_API_PROXY_TARGET ?? 'http://localhost:8000',
    changeOrigin: true,
  },
};

export default {
  dev: socialHubProxy,
  test: socialHubProxy,
  pre: socialHubProxy,
};
