/**
 * DockerForge — Frontend Logic
 * Handles form submission, SSE streaming, and dynamic UI updates.
 */

// ---- DOM Elements ----
const form = document.getElementById('forge-form');
const urlInput = document.getElementById('github-url');
const forgeBtn = document.getElementById('forge-btn');
const heroSection = document.getElementById('hero-section');
const pipelineSection = document.getElementById('pipeline-section');
const stepsContainer = document.getElementById('steps-container');
const terminalBody = document.getElementById('terminal-body');
const terminalCard = document.getElementById('terminal-card');
const dockerfileCard = document.getElementById('dockerfile-card');
const dockerfileCode = document.getElementById('dockerfile-code');
const copyBtn = document.getElementById('copy-btn');
const newForgeBtn = document.getElementById('new-forge-btn');
const newForge = document.getElementById('new-forge');

let currentJobId = null;
let eventSource = null;

// ---- SVG Icons for step states ----
const ICONS = {
    pending: '<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="3" fill="currentColor"/></svg>',
    running: '<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="5" stroke="currentColor" stroke-width="2" stroke-dasharray="4 3" fill="none"><animateTransform attributeName="transform" type="rotate" values="0 8 8;360 8 8" dur="1s" repeatCount="indefinite"/></circle></svg>',
    success: '<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M4 8L7 11L12 5" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    failed: '<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M5 5L11 11M11 5L5 11" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>',
    skipped: '<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M4 8H12" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>',
};

// ---- Form Submission ----
form.addEventListener('submit', async (e) => {
    e.preventDefault();

    const url = urlInput.value.trim();
    if (!url) return;

    // Set loading state
    forgeBtn.classList.add('loading');
    urlInput.disabled = true;

    try {
        const response = await fetch('/api/generate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ github_url: url }),
        });

        if (!response.ok) {
            const err = await response.json();
            throw new Error(err.detail || 'Failed to start pipeline.');
        }

        const data = await response.json();
        currentJobId = data.job_id;

        // Show pipeline section
        showPipeline();

        // Connect to SSE stream
        connectSSE(currentJobId);

    } catch (error) {
        addTerminalLine(`Error: ${error.message}`, 'text-error');
        resetButton();
    }
});

// ---- Show Pipeline UI ----
function showPipeline() {
    heroSection.querySelector('.hero-content').style.display = 'none';
    pipelineSection.style.display = 'block';
    dockerfileCard.style.display = 'none';
    newForge.style.display = 'none';
    terminalBody.innerHTML = '';
    addTerminalLine('DockerForge pipeline started...', 'text-info');

    // Reset all steps
    document.querySelectorAll('.step').forEach(step => {
        step.classList.remove('step-done');
        const icon = step.querySelector('.step-icon');
        icon.className = 'step-icon step-icon-pending';
        icon.innerHTML = ICONS.pending;
        step.querySelector('.step-message').textContent = '';
        const detail = step.querySelector('.step-detail');
        if (detail) {
            detail.classList.remove('visible');
            detail.textContent = '';
        }
    });
}

// ---- SSE Connection ----
function connectSSE(jobId) {
    if (eventSource) {
        eventSource.close();
    }

    eventSource = new EventSource(`/api/stream/${jobId}`);

    eventSource.addEventListener('job_state', (e) => {
        const data = JSON.parse(e.data);
        updateAllSteps(data.steps);
    });

    eventSource.addEventListener('step_update', (e) => {
        const data = JSON.parse(e.data);
        updateStep(data.step_index, data.status, data.message, data.detail);
        addTerminalLine(`[${data.name}] ${data.message}`, getStatusClass(data.status));
    });

    eventSource.addEventListener('build_error', (e) => {
        const data = JSON.parse(e.data);
        addTerminalLine(`Build attempt ${data.attempt} failed:`, 'text-error');
        const errorLines = data.error.split('\n').slice(-8);
        errorLines.forEach(line => {
            if (line.trim()) addTerminalLine(`  ${line}`, 'text-error');
        });
    });

    eventSource.addEventListener('dockerfile_updated', (e) => {
        const data = JSON.parse(e.data);
        addTerminalLine(`Dockerfile updated for attempt ${data.attempt}`, 'text-warning');
        updateDockerfileDisplay(data.dockerfile);
    });

    eventSource.addEventListener('job_complete', (e) => {
        const data = JSON.parse(e.data);
        updateAllSteps(data.steps);

        if (data.dockerfile) {
            updateDockerfileDisplay(data.dockerfile);
            dockerfileCard.style.display = 'block';
        }

        if (data.status === 'completed') {
            addTerminalLine('✅ Pipeline completed successfully!', 'text-success');
        } else {
            addTerminalLine(`❌ Pipeline failed: ${data.error || 'Unknown error'}`, 'text-error');
        }

        newForge.style.display = 'block';
        eventSource.close();
        eventSource = null;
    });

    eventSource.addEventListener('keepalive', () => {
        // Ignore keepalive
    });

    eventSource.onerror = () => {
        addTerminalLine('Connection lost. Checking status...', 'text-warning');
        eventSource.close();
        eventSource = null;

        // Try to fetch final state
        setTimeout(() => fetchJobStatus(jobId), 2000);
    };
}

// ---- Fetch Job Status (fallback) ----
async function fetchJobStatus(jobId) {
    try {
        const resp = await fetch(`/api/jobs/${jobId}`);
        if (resp.ok) {
            const data = await resp.json();
            updateAllSteps(data.steps);
            if (data.dockerfile) {
                updateDockerfileDisplay(data.dockerfile);
                dockerfileCard.style.display = 'block';
            }
            if (data.status !== 'running') {
                newForge.style.display = 'block';
            }
        }
    } catch (err) {
        addTerminalLine('Failed to fetch job status.', 'text-error');
    }
}

// ---- Update Steps ----
function updateAllSteps(steps) {
    steps.forEach((step, idx) => {
        updateStep(idx, step.status, step.message, step.detail);
    });
}

function updateStep(index, status, message, detail) {
    const stepEl = document.querySelector(`.step[data-step="${index}"]`);
    if (!stepEl) return;

    const icon = stepEl.querySelector('.step-icon');
    const msgEl = stepEl.querySelector('.step-message');
    const detailEl = stepEl.querySelector('.step-detail');

    // Update icon
    icon.className = `step-icon step-icon-${status}`;
    icon.innerHTML = ICONS[status] || ICONS.pending;

    // Update message
    if (message) {
        msgEl.textContent = message;
    }

    // Update detail
    if (detail && detailEl) {
        detailEl.textContent = detail;
        detailEl.classList.add('visible');
    }

    // Mark line as done
    if (status === 'success') {
        stepEl.classList.add('step-done');
    } else {
        stepEl.classList.remove('step-done');
    }
}

function getStatusClass(status) {
    switch (status) {
        case 'running': return 'text-info';
        case 'success': return 'text-success';
        case 'failed': return 'text-error';
        case 'skipped': return 'text-warning';
        default: return '';
    }
}

// ---- Terminal ----
function addTerminalLine(text, className = '') {
    const line = document.createElement('div');
    line.className = 'terminal-line';
    line.innerHTML = `<span class="terminal-prompt">$</span><span class="terminal-text ${className}">${escapeHtml(text)}</span>`;
    terminalBody.appendChild(line);
    terminalBody.scrollTop = terminalBody.scrollHeight;
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

// ---- Dockerfile Display ----
function updateDockerfileDisplay(content) {
    dockerfileCode.innerHTML = highlightDockerfile(content);
    dockerfileCard.style.display = 'block';
}

function highlightDockerfile(code) {
    return code.split('\n').map(line => {
        // Comments
        if (line.trim().startsWith('#')) {
            return `<span class="df-comment">${escapeHtml(line)}</span>`;
        }

        // Keywords (FROM, RUN, COPY, etc.)
        const keywords = ['FROM', 'RUN', 'COPY', 'ADD', 'WORKDIR', 'EXPOSE', 'CMD', 'ENTRYPOINT',
                          'ENV', 'ARG', 'LABEL', 'VOLUME', 'USER', 'HEALTHCHECK', 'SHELL',
                          'STOPSIGNAL', 'ONBUILD', 'MAINTAINER', 'AS'];

        let highlighted = escapeHtml(line);

        // Highlight keyword at beginning of line
        for (const kw of keywords) {
            const regex = new RegExp(`^(\\s*)(${kw})\\b`, 'i');
            if (regex.test(line)) {
                highlighted = highlighted.replace(
                    regex,
                    `$1<span class="df-keyword">${kw}</span>`
                );
                break;
            }
        }

        // Highlight flags (--flag=value)
        highlighted = highlighted.replace(/(--[\w-]+=?)/g, '<span class="df-flag">$1</span>');

        // Highlight $VARIABLE and ${VARIABLE}
        highlighted = highlighted.replace(/(\$\{?\w+\}?)/g, '<span class="df-variable">$1</span>');

        // Highlight quoted strings
        highlighted = highlighted.replace(/("(?:[^"\\]|\\.)*")/g, '<span class="df-string">$1</span>');
        highlighted = highlighted.replace(/('(?:[^'\\]|\\.)*')/g, '<span class="df-string">$1</span>');

        return highlighted;
    }).join('\n');
}

// ---- Copy to Clipboard ----
copyBtn.addEventListener('click', async () => {
    const code = dockerfileCode.textContent;
    try {
        await navigator.clipboard.writeText(code);
        copyBtn.classList.add('copied');
        copyBtn.querySelector('span').textContent = 'Copied!';
        setTimeout(() => {
            copyBtn.classList.remove('copied');
            copyBtn.querySelector('span').textContent = 'Copy';
        }, 2000);
    } catch {
        // Fallback
        const textarea = document.createElement('textarea');
        textarea.value = code;
        document.body.appendChild(textarea);
        textarea.select();
        document.execCommand('copy');
        document.body.removeChild(textarea);
        copyBtn.querySelector('span').textContent = 'Copied!';
        setTimeout(() => {
            copyBtn.querySelector('span').textContent = 'Copy';
        }, 2000);
    }
});

// ---- New Forge ----
newForgeBtn.addEventListener('click', () => {
    resetUI();
});

function resetUI() {
    pipelineSection.style.display = 'none';
    heroSection.querySelector('.hero-content').style.display = 'block';
    urlInput.value = '';
    resetButton();
    dockerfileCard.style.display = 'none';
    newForge.style.display = 'none';
    currentJobId = null;
}

function resetButton() {
    forgeBtn.classList.remove('loading');
    urlInput.disabled = false;
}
