import {ensureEditionsFile} from './branding.mjs'

ensureEditionsFile(new URL('../../',import.meta.url),process.env.PF_EDITIONS_FILE)
