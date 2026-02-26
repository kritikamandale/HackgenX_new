import express from 'express';
import jwt from 'jsonwebtoken';
import { User } from '../models/User.js';

const router = express.Router();
const JWT_SECRET = process.env.JWT_SECRET || 'hackathon_secret_key_123';

// ─── Auth Middleware ──────────────────────────────────────────────────────────
const authMiddleware = (req, res, next) => {
    const token = req.header('Authorization')?.replace('Bearer ', '');
    if (!token) return res.status(401).json({ message: 'No token' });
    try {
        req.user = jwt.verify(token, JWT_SECRET);
        next();
    } catch (err) {
        res.status(401).json({ message: 'Token invalid' });
    }
};

// Register Citizen, Field Worker, Officer, Commissioner, or Admin
router.post('/register', async (req, res) => {
    try {
        const { name, email, password, role, department, phone } = req.body;

        if (!name || !email || !password) {
            return res.status(400).json({ message: 'Please provide all required fields' });
        }

        const allowedRoles = ['citizen', 'admin', 'field_worker', 'officer', 'commissioner'];
        const userRole = allowedRoles.includes(role) ? role : 'citizen';

        const existingUser = await User.findOne({ email });
        if (existingUser) return res.status(400).json({ message: 'User already exists' });

        const user = new User({
            name,
            email,
            password,
            role: userRole,
            department: department || null,
            phone: phone || null
        });
        await user.save();

        const token = jwt.sign(
            { userId: user._id, role: user.role, department: user.department, name: user.name },
            JWT_SECRET,
            { expiresIn: '1d' }
        );
        res.status(201).json({
            token,
            user: { id: user._id, name: user.name, role: user.role, department: user.department }
        });
    } catch (error) {
        console.error('Registration error:', error);
        res.status(500).json({ message: 'Server error', error: error.message });
    }
});

// Login User
router.post('/login', async (req, res) => {
    try {
        const { email, password } = req.body;

        if (!email || !password) {
            return res.status(400).json({ message: 'Please provide email and password' });
        }

        const user = await User.findOne({ email });
        if (!user) return res.status(400).json({ message: 'Invalid credentials' });

        const isMatch = await user.comparePassword(password);
        if (!isMatch) return res.status(400).json({ message: 'Invalid credentials' });

        const token = jwt.sign(
            { userId: user._id, role: user.role, department: user.department, name: user.name },
            JWT_SECRET,
            { expiresIn: '1d' }
        );
        res.json({
            token,
            user: { id: user._id, name: user.name, role: user.role, department: user.department }
        });
    } catch (error) {
        console.error('Login error:', error);
        res.status(500).json({ message: 'Server error', error: error.message });
    }
});

// Get all field workers in a department (for officer to assign)
router.get('/field-workers', async (req, res) => {
    const token = req.header('Authorization')?.replace('Bearer ', '');
    if (!token) return res.status(401).json({ message: 'No token' });
    try {
        const decoded = jwt.verify(token, JWT_SECRET);
        if (!['officer', 'admin', 'commissioner'].includes(decoded.role)) {
            return res.status(403).json({ message: 'Access denied' });
        }
        const dept = req.query.department || decoded.department;
        const workers = await User.find({ role: 'field_worker', department: dept }, 'name email department');
        res.json(workers);
    } catch (err) {
        res.status(401).json({ message: 'Token invalid' });
    }
});

// ── GET /api/auth/me — Full profile for logged-in user ────────────────────────
router.get('/me', authMiddleware, async (req, res) => {
    try {
        const user = await User.findById(req.user.userId).select('-password');
        if (!user) return res.status(404).json({ message: 'User not found' });
        res.json(user);
    } catch (err) {
        res.status(500).json({ message: 'Server error' });
    }
});

// ── PUT /api/auth/profile — Update citizen profile ────────────────────────────
router.put('/profile', authMiddleware, async (req, res) => {
    try {
        const { name, phone, ward, address, profilePicture, notifyEmail, notifySMS } = req.body;
        const updates = {};
        if (name) updates.name = name;
        if (phone !== undefined) updates.phone = phone;
        if (ward !== undefined) updates.ward = ward;
        if (address !== undefined) updates.address = address;
        if (profilePicture !== undefined) updates.profilePicture = profilePicture;
        if (notifyEmail !== undefined) updates.notifyEmail = notifyEmail;
        if (notifySMS !== undefined) updates.notifySMS = notifySMS;

        const user = await User.findByIdAndUpdate(
            req.user.userId,
            { $set: updates },
            { new: true, select: '-password' }
        );
        if (!user) return res.status(404).json({ message: 'User not found' });

        // Recalculate citizen score based on profile completeness
        let score = 30; // base
        if (user.phone) score += 15;
        if (user.ward) score += 15;
        if (user.address) score += 10;
        if (user.profilePicture) score += 10;
        if (user.emailVerified) score += 20;
        await User.findByIdAndUpdate(req.user.userId, { citizenScore: Math.min(score, 100) });

        res.json({ message: 'Profile updated', user: { ...user.toObject(), citizenScore: score } });
    } catch (err) {
        console.error(err);
        res.status(500).json({ message: 'Server error' });
    }
});

export default router;

