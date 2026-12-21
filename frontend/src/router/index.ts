import { createRouter, createWebHistory } from 'vue-router'
import DashboardView from '../views/DashboardView.vue'
import ReviewView from '../views/ReviewView.vue'
import ViewerView from '../views/ViewerView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'dashboard', component: DashboardView },
    { path: '/viewer', name: 'viewer', component: ViewerView },
    { path: '/review', name: 'review', component: ReviewView },
    // The old app fell back to the dashboard for unknown hashes; keep that behavior.
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

export default router
