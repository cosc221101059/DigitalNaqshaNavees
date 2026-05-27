// Initialize Lucide icons
lucide.createIcons();

const THEME_STORAGE_KEY = 'dnn_theme';

function getPreferredTheme() {
    const savedTheme = localStorage.getItem(THEME_STORAGE_KEY);
    if (savedTheme === 'light' || savedTheme === 'dark') return savedTheme;
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function applyTheme(theme) {
    const html = document.documentElement;
    const isLight = theme === 'light';
    html.classList.toggle('light', isLight);
    html.classList.toggle('dark', !isLight);
    localStorage.setItem(THEME_STORAGE_KEY, isLight ? 'light' : 'dark');

    document.querySelectorAll('[data-theme-toggle]').forEach((btn) => {
        btn.setAttribute('aria-label', isLight ? 'Switch to dark mode' : 'Switch to light mode');
        btn.setAttribute('title', isLight ? 'Switch to dark mode' : 'Switch to light mode');
        btn.innerHTML = isLight
            ? '<i data-lucide="moon" class="w-4 h-4"></i><span class="hidden sm:inline">Dark</span>'
            : '<i data-lucide="sun" class="w-4 h-4"></i><span class="hidden sm:inline">Light</span>';
    });
    lucide.createIcons();
}

function toggleTheme() {
    const currentTheme = document.documentElement.classList.contains('light') ? 'light' : 'dark';
    applyTheme(currentTheme === 'light' ? 'dark' : 'light');
}

function getThemeToggleMarkup(compact = false) {
    const cls = compact ? 'theme-toggle-btn compact' : 'theme-toggle-btn';
    return `<button type="button" class="${cls}" data-theme-toggle></button>`;
}

function ensureStandaloneThemeToggle() {
    if (document.getElementById('floating-theme-toggle')) return;
    if (document.getElementById('main-nav')) return;

    const wrapper = document.createElement('div');
    wrapper.id = 'floating-theme-toggle';
    wrapper.className = 'fixed top-4 right-4 z-50';
    wrapper.innerHTML = getThemeToggleMarkup(true);
    document.body.appendChild(wrapper);
}

function bindThemeToggles() {
    document.querySelectorAll('[data-theme-toggle]').forEach((btn) => {
        if (btn.dataset.boundThemeToggle === '1') return;
        btn.dataset.boundThemeToggle = '1';
        btn.addEventListener('click', toggleTheme);
    });
    applyTheme(getPreferredTheme());
}

// Custom Component Loader (Basic)
async function loadComponents() {
    const elements = document.querySelectorAll('[data-include]');
    for (let el of elements) {
        const file = el.getAttribute('data-include');
        try {
            const response = await fetch(file);
            if (response.ok) {
                const text = await response.text();
                el.innerHTML = text;
                // Re-initialize icons in newly added components
                lucide.createIcons();
            } else {
                console.error(`Failed to load component: ${file}`);
            }
        } catch (error) {
            console.error(`Error loading component: ${file}`, error);
        }
    }
}

// Auth checks
function requireAuth(destinationStr) {
    const token = localStorage.getItem('dnn_token');
    if (!token) {
        window.location.href = 'login.html';
        return false;
    }
    if (destinationStr) window.location.href = destinationStr;
    return true;
}

// Used on nav <a> tags that need auth — returns false to prevent navigation if not authed
function requireAuthHref(dest) {
    const token = localStorage.getItem('dnn_token');
    if (!token) {
        window.location.href = 'login.html';
        return false;
    }
    return true; // allow the normal href navigation
}

function checkAuthUI() {
    const token = localStorage.getItem('dnn_token');
    const authContainer = document.getElementById('auth-buttons');
    if (!authContainer) return;

    if (token) {
        const role = localStorage.getItem('dnn_role');
        if (role === 'admin' || role === 'superadmin') {
            authContainer.innerHTML = `${getThemeToggleMarkup(true)}`;
            authContainer.style.display = '';
        } else {
            authContainer.innerHTML = `
                ${getThemeToggleMarkup(true)}
                <a href="profile.html" class="text-[13px] font-medium text-zinc-400 transition-all duration-300 hover:text-indigo-400 hover:drop-shadow-[0_0_10px_rgba(99,102,241,0.8)] hidden sm:block">Profile</a>
                <button onclick="navigate('logout')" class="text-[13px] font-medium text-zinc-400 transition-all duration-300 hover:text-indigo-400 hover:drop-shadow-[0_0_10px_rgba(99,102,241,0.8)] hidden sm:block">Logout</button>
                <a href="Dashboard.html" onclick="return requireAuthHref('Dashboard.html')" class="px-4 py-2 text-[13px] font-semibold text-black bg-white border border-transparent rounded-full hover:bg-zinc-200 transition-all hover-glow">
                    Workspace
                </a>
            `;
        }
    } else {
        // Default: logged out state
        authContainer.innerHTML = `
            ${getThemeToggleMarkup(true)}
            <a href="login.html" class="text-[13px] font-medium text-zinc-400 transition-all duration-300 hover:text-indigo-400 hover:drop-shadow-[0_0_10px_rgba(99,102,241,0.8)] hidden sm:block">Login</a>
            <a href="register.html" class="px-4 py-2 text-[13px] font-semibold text-black bg-white border border-transparent rounded-full hover:bg-zinc-200 transition-all hover-glow">
                Start Generating
            </a>
        `;
    }
}

// Navigation logic (Simplified for multi-page routing)
function navigate(viewId) {
    if (viewId === 'landing') {
        window.location.href = 'index.html';
    } else if (viewId === 'login') {
        window.location.href = 'login.html';
    } else if (viewId === 'signup') {
        window.location.href = 'register.html';
    } else if (viewId === 'logout') {
        localStorage.removeItem('dnn_token');
        localStorage.removeItem('dnn_role');
        window.location.reload();
    }
}

// Telemetry Sliders
document.querySelectorAll('.telemetry-slider').forEach(slider => {
    slider.addEventListener('input', function() {
        const value = (this.value - this.min) / (this.max - this.min) * 100;
        if(this.classList.contains('blue-track')){
                this.style.background = `linear-gradient(90deg, #4f46e5 ${value}%, #262626 ${value}%)`;
        } else if(this.classList.contains('purple-track')) {
                this.style.background = `linear-gradient(90deg, #7c3aed ${value}%, #262626 ${value}%)`;
        }
    });
});

// Intersection Observer for Scroll Animations
const observerOptions = {
    threshold: 0.1,
    rootMargin: '0px 0px -100px 0px'
};

const observer = new IntersectionObserver((entries) => {
    entries.forEach(entry => {
        if (entry.isIntersecting) {
            entry.target.classList.add('active');
        }
    });
}, observerOptions);

// Floating Navbar on scroll
window.addEventListener('scroll', () => {
    const nav = document.getElementById('main-nav');
    if (nav) {
        if (window.scrollY > 20) {
            nav.classList.remove('top-0', 'w-full', 'border-b', 'border-white/5', 'bg-[#030303]/80');
            nav.classList.add('top-4', 'w-[calc(100%-2rem)]', 'max-w-[1200px]', 'rounded-2xl', 'border', 'border-white/10', 'bg-[#0a0a0a]/90', 'shadow-[0_10px_30px_rgba(0,0,0,0.5)]');
        } else {
            nav.classList.add('top-0', 'w-full', 'border-b', 'border-white/5', 'bg-[#030303]/80');
            nav.classList.remove('top-4', 'w-[calc(100%-2rem)]', 'max-w-[1200px]', 'rounded-2xl', 'border', 'border-white/10', 'bg-[#0a0a0a]/90', 'shadow-[0_10px_30px_rgba(0,0,0,0.5)]');
        }
    }
});

// Parallax effect on scroll
let ticking = false;
window.addEventListener('scroll', () => {
    if (!ticking) {
        window.requestAnimationFrame(() => {
            const scrolled = window.pageYOffset;
            const parallaxElements = document.querySelectorAll('.parallax');
            
            parallaxElements.forEach((el, index) => {
                const speed = (index + 1) * 0.05;
                el.style.transform = `translateY(${scrolled * speed}px)`;
            });
            
            ticking = false;
        });
        ticking = true;
    }
});

// Magnetic button effect
document.querySelectorAll('.magnetic').forEach(button => {
    button.addEventListener('mousemove', (e) => {
        const rect = button.getBoundingClientRect();
        const x = e.clientX - rect.left - rect.width / 2;
        const y = e.clientY - rect.top - rect.height / 2;
        
        button.style.transform = `translate(${x * 0.3}px, ${y * 0.3}px)`;
    });
    
    button.addEventListener('mouseleave', () => {
        button.style.transform = 'translate(0, 0)';
    });
});

// Smooth scrolling for anchor links
document.querySelectorAll('a[href^="#"]').forEach(anchor => {
    anchor.addEventListener('click', function (e) {
        const href = this.getAttribute('href');
        // Only run on the current page if it's an anchor
        if (href !== '#' && href.length > 1 && window.location.pathname.endsWith('index.html')) {
            e.preventDefault();
            const target = document.querySelector(href);
            if (target) {
                target.scrollIntoView({
                    behavior: 'smooth',
                    block: 'start'
                });
            }
        } else if(href !== '#' && href.length > 1) {
            // If on another page, route to index + hash
            window.location.href = 'index.html' + href;
        }
    });
});

// Add shimmer effect to loading states
const addShimmerEffect = () => {
    document.querySelectorAll('.shimmer').forEach(el => {
        el.style.backgroundPosition = '1000px 0';
    });
};

// Initialize animations and components on load
window.addEventListener('load', async () => {
    addShimmerEffect();
    await loadComponents();
    checkAuthUI();
    ensureStandaloneThemeToggle();
    bindThemeToggles();
    
    // Delay observing .reveal elements until after components load to ensure they exist
    setTimeout(() => {
        document.querySelectorAll('.reveal').forEach((el) => observer.observe(el));
    }, 100);
});
