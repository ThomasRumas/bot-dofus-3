import { createRouter, createWebHistory } from 'vue-router'
import BotView from '../views/BotView.vue'
import DashboardView from '../views/DashboardView.vue'
import ReviewView from '../views/ReviewView.vue'
import ViewerView from '../views/ViewerView.vue'

declare module 'vue-router' {
  interface RouteMeta {
    /** Shell header title for the route (consumed by App.vue). */
    title?: string
  }
}

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'bot', component: BotView, meta: { title: 'Harvest workspace' } },
    {
      path: '/dashboard',
      name: 'dashboard',
      component: DashboardView,
      meta: { title: 'Dashboard' },
    },
    { path: '/viewer', name: 'viewer', component: ViewerView, meta: { title: 'Map explorer' } },
    { path: '/review', name: 'review', component: ReviewView, meta: { title: 'Review mappings' } },
    // The old app fell back to the dashboard for unknown hashes; unknown routes now
    // fall back to the bot-launch page, the default route.
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

export default router
