import { defineStore } from 'pinia'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    accessToken: '' as string,
  }),
  actions: {
    setAccessToken(token: string) {
      this.accessToken = token
    },
    clear() {
      this.accessToken = ''
    },
  },
})
