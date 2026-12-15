<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from "vue";
import { RouterView, START_LOCATION, useRoute, useRouter } from "vue-router";
import { Monitor, Moon, Sun } from "@lucide/vue";

import AppSelfUpdatePanel from "./components/app/AppSelfUpdatePanel.vue";
import AppSidebar from "./components/app/AppSidebar.vue";
import AppTopbar from "./components/app/AppTopbar.vue";
import { provideRouteRefreshRegistry } from "./components/app/routeRefresh";
import { useAuthStore } from "./stores/auth";
import { errorMessage } from "./stores/storeState";
import { themePreferenceLabels, useWebuiTheme } from "./theme";

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const {
  preference: themePreference,
  effectiveTheme,
  nextPreference,
  naiveTheme,
  themeOverrides,
  cycleThemePreference,
} = useWebuiTheme();
const routeRefreshRegistry = provideRouteRefreshRegistry();

const showShell = computed(
  () => route.name !== "login" && route.name !== "setup" && auth.authenticated,
);
const themePreferenceIcon = computed(() => {
  if (themePreference.value === "dark") {
    return Moon;
  }
  if (themePreference.value === "light") {
    return Sun;
  }
  return Monitor;
});
const themeButtonTitle = computed(() => {
  const systemState =
    themePreference.value === "system" ? ` (${effectiveTheme.value})` : "";
  return `Theme: ${themePreferenceLabels[themePreference.value]}${systemState}`;
});
const themeButtonAriaLabel = computed(
  () =>
    `${themeButtonTitle.value}. Switch to ${themePreferenceLabels[
      nextPreference.value
    ].toLowerCase()}.`,
);

const topbar = ref<InstanceType<typeof AppTopbar> | null>(null);

// A route change replaces the page without a page load, so the browser neither
// announces it nor keeps focus on a link that goes away. Start the new page at its
// heading; a view that moves focus itself does so later, when it mounts.
const stopFocusingTitle = router.afterEach((to, from, failure) => {
  if (failure || from === START_LOCATION || to.path === from.path) {
    return;
  }
  void nextTick(() => topbar.value?.focusTitle());
});
onBeforeUnmount(stopFocusingTitle);

async function refreshCurrentView(): Promise<void> {
  await routeRefreshRegistry.refresh();
}

const logoutError = ref("");

async function handleLogout(): Promise<void> {
  logoutError.value = "";
  try {
    await auth.logout();
  } catch (error_) {
    // The server kept the session, so stay in the shell and show why.
    logoutError.value = errorMessage(error_);
    return;
  }
  await router.replace({ name: "login" });
}
</script>

<template>
  <n-config-provider :theme="naiveTheme" :theme-overrides="themeOverrides">
    <n-message-provider>
      <div class="app-shell" :class="{ centered: !showShell }">
        <AppSidebar v-if="showShell" />

        <main class="main-panel">
          <AppTopbar
            v-if="showShell"
            ref="topbar"
            :title="String(route.meta.title ?? route.name ?? 'Dashboard')"
            :theme-button-title="themeButtonTitle"
            :theme-button-aria-label="themeButtonAriaLabel"
            :theme-preference-icon="themePreferenceIcon"
            @cycle-theme="cycleThemePreference"
            @refresh="refreshCurrentView"
            @logout="handleLogout"
          />

          <n-alert
            v-if="showShell && logoutError"
            class="logout-error"
            type="error"
            role="alert"
          >
            {{ logoutError }}
          </n-alert>

          <AppSelfUpdatePanel v-if="showShell" />

          <RouterView v-slot="routeSlot">
            <Transition name="route-shift" mode="out-in">
              <component
                v-if="routeSlot?.Component"
                :is="routeSlot.Component"
                :key="route.fullPath"
              />
            </Transition>
          </RouterView>
        </main>
      </div>
    </n-message-provider>
  </n-config-provider>
</template>

<style scoped>
.app-shell {
  display: grid;
  grid-template-columns: 248px minmax(0, 1fr);
  min-height: 100vh;
}

.app-shell.centered {
  display: block;
}

.main-panel {
  min-width: 0;
  padding: 24px;
}

.logout-error {
  margin-bottom: 16px;
}

@media (--wud-app-shell) {
  .app-shell {
    grid-template-columns: minmax(0, 1fr);
    /* Keep spare height in the page, not in the navigation bar above it. */
    grid-template-rows: auto minmax(0, 1fr);
  }

  .main-panel {
    padding: 16px;
  }
}

@media (--wud-compact) {
  :deep(.inline-actions .n-button) {
    min-width: var(--size-touch-target);
    min-height: var(--size-touch-target);
  }

  :deep(.inline-actions .n-button--circle) {
    min-width: var(--size-touch-target);
  }
}
</style>
