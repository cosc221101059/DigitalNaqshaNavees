from sqlalchemy import Column, Integer, String, Float, DECIMAL, ForeignKey, TIMESTAMP, func
from sqlalchemy.orm import relationship
from app.database import Base

class PlotInput(Base):
    __tablename__ = "plot_input"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    plot_width = Column(DECIMAL(10, 2), nullable=False)
    plot_length = Column(DECIMAL(10, 2), nullable=False)
    area = Column(DECIMAL(12, 2))
    created_at = Column(TIMESTAMP, server_default=func.now())

    # Relationships
    user = relationship("User", backref="plot_inputs")
    room_requirements = relationship("RoomRequirement", back_populates="plot", cascade="all, delete-orphan")
    generated_layouts = relationship("GeneratedLayout", back_populates="plot", cascade="all, delete-orphan")


class RoomRequirement(Base):
    __tablename__ = "room_requirement"

    id = Column(Integer, primary_key=True, index=True)
    plot_id = Column(Integer, ForeignKey("plot_input.id", ondelete="CASCADE"), nullable=False)
    
    master_suites = Column(Integer, default=0)
    bedrooms = Column(Integer, default=0)
    bathrooms = Column(Integer, default=0)
    kitchen = Column(Integer, default=0)
    living_room = Column(Integer, default=0)
    dining_room = Column(Integer, default=0)
    garage = Column(Integer, default=0)
    lawn = Column(Integer, default=0)
    store_room = Column(Integer, default=0)
    study_room = Column(Integer, default=0)
    guest_room = Column(Integer, default=0)
    
    created_at = Column(TIMESTAMP, server_default=func.now())

    # Relationship
    plot = relationship("PlotInput", back_populates="room_requirements")


class GeneratedLayout(Base):
    __tablename__ = "generated_layout"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    plot_id = Column(Integer, ForeignKey("plot_input.id", ondelete="CASCADE"), nullable=False)
    
    layout_image = Column(String(500), nullable=False) # URL or path to image
    generation_time = Column(Float)
    status = Column(String(50), default='generated')
    created_at = Column(TIMESTAMP, server_default=func.now())

    # Relationships
    user = relationship("User", backref="generated_layouts")
    plot = relationship("PlotInput", back_populates="generated_layouts")
