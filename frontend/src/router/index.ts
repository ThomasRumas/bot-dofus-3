import { createRouter, createWebHistory } from 'vue-router'
import BotView from '../views/BotView.vue'
import DashboardView from '../views/DashboardView.vue'
import ReviewView from '../views/ReviewView.vue'
import ViewerView from '../views/ViewerView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'bot', component: BotView },
    { path: '/dashboard', name: 'dashboard', component: DashboardView },
    { path: '/viewer', name: 'viewer', component: ViewerView },
    { path: '/review', name: 'review', component: ReviewView },
    // The old app fell back to the dashboard for unknown hashes; unknown routes now
    // fall back to the bot-launch page, the default route.
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

export default router
