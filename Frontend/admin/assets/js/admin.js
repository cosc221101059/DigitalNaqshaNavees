/**
 * admin.js - Shared Admin Dashboard Scripts
 * Handles Theme Toggling (Dark/Light) and Sidebar Collapse
 */

// Admin Auth Check
(function() {
    const token = localStorage.getItem('dnn_token');
    const role = localStorage.getItem('dnn_role');
    if (!token || (role !== 'admin' && role !== 'superadmin')) {
        window.location.href = '../user/login.html';
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (role === 'superadmin') {
            document.querySelectorAll('.superadmin-only').forEach(el => {
                el.style.display = 'flex';
            });
        }
    });
})();

document.addEventListener('DOMContentLoaded', () => {
    // Admin Logout Handler
    const logoutBtns = document.querySelectorAll('.admin-logout-btn');
    logoutBtns.forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.preventDefault();
            localStorage.removeItem('dnn_token');
            localStorage.removeItem('dnn_role');
            window.location.href = '../user/login.html';
        });
    });

    // 1. Initialize Icons
    if (typeof lucide !== 'undefined') {
        lucide.createIcons();
    }

    // 2. Theme Management (sync with user-site key `dnn_theme` when present)
    const htmlElement = document.documentElement;
    const themeToggleBtn = document.getElementById('theme-toggle');
    const themeIcon = document.getElementById('theme-icon');

    const dnnTheme = localStorage.getItem('dnn_theme');
    if (dnnTheme === 'light' || dnnTheme === 'dark') {
        localStorage.setItem('theme', dnnTheme);
    }

    const currentTheme = localStorage.getItem('theme') ? localStorage.getItem('theme') : 'dark';

    if (currentTheme === 'dark') {
        htmlElement.classList.add('dark');
        if (themeIcon) updateThemeIcon(true);
    } else {
        htmlElement.classList.remove('dark');
        if (themeIcon) updateThemeIcon(false);
    }

    if (themeToggleBtn) {
        themeToggleBtn.addEventListener('click', () => {
            const isDark = htmlElement.classList.toggle('dark');
            const mode = isDark ? 'dark' : 'light';
            localStorage.setItem('theme', mode);
            localStorage.setItem('dnn_theme', mode);
            updateThemeIcon(isDark);
        });
    }

    function updateThemeIcon(isDark) {
        if (!themeIcon) return;
        // If dark, show sun icon (to toggle to light). If light, show moon icon.
        if (isDark) {
            themeIcon.setAttribute('data-lucide', 'sun');
        } else {
            themeIcon.setAttribute('data-lucide', 'moon');
        }
        lucide.createIcons({
            nameAttr: 'data-lucide',
            attrs: {
                class: 'sidebar-icon w-5 h-5'
            }
        });
    }

    // 3. Sidebar Collapse Management (Desktop)
    const sidebar = document.getElementById('admin-sidebar');
    const sidebarToggleBtn = document.getElementById('sidebar-toggle');
    const isSidebarCollapsed = localStorage.getItem('sidebarCollapsed') === 'true';

    // Apply initial state without animation overhead if possible
    if (isSidebarCollapsed && window.innerWidth > 1024) {
        sidebar.classList.add('collapsed');
    }

    if (sidebarToggleBtn && sidebar) {
        sidebarToggleBtn.addEventListener('click', () => {
            // Mobile bypass
            if (window.innerWidth <= 1024) return;
            
            sidebar.classList.toggle('collapsed');
            localStorage.setItem('sidebarCollapsed', sidebar.classList.contains('collapsed'));
        });
    }

    // 4. Mobile Menu Management
    const mobileMenuBtn = document.getElementById('mobile-menu-btn');
    const sidebarOverlay = document.getElementById('sidebar-overlay');
    const sidebarCloseBtn = document.getElementById('sidebar-close-btn');

    function toggleMobileMenu() {
        if (window.innerWidth > 1024) return;
        
        const isOpen = sidebar.classList.contains('mobile-open');
        if (isOpen) {
            sidebar.classList.remove('mobile-open');
            sidebarOverlay.classList.remove('active');
            document.body.style.overflow = '';
        } else {
            sidebar.classList.add('mobile-open');
            sidebarOverlay.classList.add('active');
            document.body.style.overflow = 'hidden'; // Prevent background scrolling
        }
    }

    if (mobileMenuBtn) mobileMenuBtn.addEventListener('click', toggleMobileMenu);
    if (sidebarOverlay) sidebarOverlay.addEventListener('click', toggleMobileMenu);
    if (sidebarCloseBtn) sidebarCloseBtn.addEventListener('click', toggleMobileMenu);

    // 5. Active Link Highlighting
    const currentPath = window.location.pathname.split('/').pop() || 'index.html';
    const navLinks = document.querySelectorAll('.sidebar-link');
    
    navLinks.forEach(link => {
        const linkPath = link.getAttribute('href');
        if (linkPath === currentPath || (currentPath === '' && linkPath === 'index.html')) {
            link.classList.add('active');
        } else {
            link.classList.remove('active');
        }
    });
});
