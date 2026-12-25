<script setup lang="ts">
import type { ApiError } from '../api'
defineProps<{ error: ApiError }>()
</script>
<template>
  <div role="alert" class="error-banner"><p>{{ error.message }}</p>
    <p v-for="(field, i) in error.fields" :key="i">{{ field.loc.join('.') }}：{{ field.type }}</p>
    <p v-if="error.retryAfter">Retry-After：{{ error.retryAfter }}</p>
    <small v-if="error.requestId">请求 ID：{{ error.requestId }}</small>
  </div>
</template>
