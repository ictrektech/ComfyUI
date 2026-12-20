export const base = '/app/com.ictrek.comfyui/'
export const MAX_OUTPUTS = 8
export const MAX_INPUTS = 64
export const REGION_COLORS = ['#4A90E2', '#38A169', '#D69E2E', '#805AD5', '#E53E3E', '#319795']
export const REMOTE_COMMAND_ID = 'Vos.RemoteSelection.Open'
export const RECOMMEND_COMMAND_ID = 'Vos.RemoteSelection.Recommend'
export const SELECTION_COMMANDS = [REMOTE_COMMAND_ID, RECOMMEND_COMMAND_ID]
export const FORBIDDEN_TYPES = new Set([
  'MODEL', 'CLIP', 'VAE', 'CONDITIONING', 'CONTROL_NET', 'GUIDER', 'SAMPLER', 'SIGMAS',
  'NOISE', 'MODEL_PATCH', 'CLIP_VISION', 'CLIP_VISION_OUTPUT', 'STYLE_MODEL', 'GLIGEN',
  'UPSCALE_MODEL', 'AUDIO_ENCODER', 'AUDIO_ENCODER_OUTPUT'
])
export const SCALAR_TYPES = new Set(['INT', 'FLOAT', 'STRING', 'BOOLEAN', 'COMBO'])
export const HEAVY_NODE = /sampler|upscale|vae|encode|decode|checkpoint|model|clip|controlnet|lora|diffusion|adapter|segment|interpolat|noise|guider|scheduler|patch|face|depth|pose|tile|mask/i
