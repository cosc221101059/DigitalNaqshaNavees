CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    email VARCHAR(150) UNIQUE NOT NULL,
    phone VARCHAR(20),
    password VARCHAR(255) NOT NULL,
    role VARCHAR(50) DEFAULT 'user',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE admin (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    email VARCHAR(150) UNIQUE NOT NULL,
    password VARCHAR(255) NOT NULL,
    role VARCHAR(50) DEFAULT 'admin',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE contact_queries (
    id SERIAL PRIMARY KEY,
    user_id INT,
    name VARCHAR(100) NOT NULL,
    email VARCHAR(150) NOT NULL,
    subject VARCHAR(200),
    message TEXT NOT NULL,
    status VARCHAR(50) DEFAULT 'pending',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_contact_user
        FOREIGN KEY(user_id)
        REFERENCES users(id)
        ON DELETE CASCADE
);

CREATE TABLE plot_input (
    id SERIAL PRIMARY KEY,
    user_id INT NOT NULL,
    plot_width DECIMAL(10,2) NOT NULL,
    plot_length DECIMAL(10,2) NOT NULL,
    area DECIMAL(12,2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_plot_user
        FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE
);

CREATE TABLE room_requirement (
    id SERIAL PRIMARY KEY,
    plot_id INT NOT NULL,

    bedrooms INT,
    bathrooms INT,
    kitchen INT,
    living_room INT,
    dining_room INT,
    garage INT,
    lawn INT,
    store_room INT,
    study_room INT,
    guest_room INT,

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_room_plot
        FOREIGN KEY (plot_id)
        REFERENCES plot_input(id)
        ON DELETE CASCADE
);

CREATE TABLE generated_layout (
    id SERIAL PRIMARY KEY,
    user_id INT NOT NULL,
    plot_id INT NOT NULL,

    layout_image TEXT NOT NULL,
    generation_time FLOAT,
    status VARCHAR(50) DEFAULT 'generated',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_layout_user
        FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    CONSTRAINT fk_layout_plot
        FOREIGN KEY (plot_id)
        REFERENCES plot_input(id)
        ON DELETE CASCADE
);
